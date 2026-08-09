"""Belegupload: Hashen, Deduplizieren, Ablegen."""

from __future__ import annotations

import hashlib
import logging
import mimetypes
import uuid
from pathlib import Path

from fastapi import UploadFile
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.base import utcnow
from app.models.attachment import OCR_NEEDS_REVIEW, OCR_PENDING, Attachment
from app.models.transaction import Transaction

log = logging.getLogger(__name__)

_CHUNK = 1024 * 1024

# Nur zur Bestimmung der Dateiendung. Alles andere landet als .bin — der
# tatsächliche Typ steht ohnehin in mime_type.
_EXTENSION_FALLBACK = ".bin"


async def _hash_and_buffer(upload: UploadFile) -> tuple[str, bytes]:
    """Liest den Upload einmal, gibt sha256 und Inhalt zurück."""
    digest = hashlib.sha256()
    chunks: list[bytes] = []

    await upload.seek(0)
    while chunk := await upload.read(_CHUNK):
        digest.update(chunk)
        chunks.append(chunk)

    return digest.hexdigest(), b"".join(chunks)


def _extension_for(upload: UploadFile) -> str:
    """Endung aus dem Dateinamen, sonst aus dem MIME-Typ, sonst .bin."""
    if upload.filename:
        suffix = Path(upload.filename).suffix.lower()
        # Endungen wie ".jpeg" sind fein, ".php.jpg" oder Pfadanteile nicht —
        # der Dateiname kommt vom Client und geht in einen Pfad.
        if suffix and suffix.isascii() and suffix[1:].isalnum() and len(suffix) <= 6:
            return suffix

    if upload.content_type:
        guessed = mimetypes.guess_extension(upload.content_type)
        if guessed:
            return guessed

    return _EXTENSION_FALLBACK


def storage_path(settings: Settings, user_id: uuid.UUID, sha256: str, extension: str) -> Path:
    """<DATA_DIR>/receipts/<user_id>/YYYY/MM/<sha256>.<ext>

    Der Hash ist der Dateiname: identischer Inhalt ergibt identischen Pfad,
    ein Doppelupload kann also nichts überschreiben, was nicht ohnehin
    byte-gleich wäre.

    Der Benutzer steht **im Pfad**, nicht nur in der Tabelle. Ohne ihn
    schrieben zwei Personen, die denselben Bon fotografieren, in dieselbe
    Datei — und die Retention der einen löschte das Bild der anderen, während
    deren DB-Zeile weiter darauf zeigt.
    """
    now = utcnow()
    return (
        settings.receipts_dir / str(user_id) / f"{now:%Y}" / f"{now:%m}" / f"{sha256}{extension}"
    )


async def find_by_sha256(
    session: AsyncSession, user_id: uuid.UUID, sha256: str
) -> Attachment | None:
    """Dedupliziert innerhalb eines Benutzers — siehe ``uq_attachments_user_id_sha256``."""
    return await session.scalar(
        select(Attachment).where(Attachment.user_id == user_id, Attachment.sha256 == sha256)
    )


async def store_upload(
    session: AsyncSession,
    upload: UploadFile,
    settings: Settings,
    user_id: uuid.UUID,
) -> tuple[Attachment, bool]:
    """Legt einen Beleg ab.

    Gibt ``(attachment, is_duplicate)`` zurück. Bei einem bekannten sha256
    wird weder eine Datei geschrieben noch eine Zeile angelegt — der
    vorhandene Datensatz kommt unverändert zurück.
    """
    sha256, content = await _hash_and_buffer(upload)

    existing = await find_by_sha256(session, user_id, sha256)
    if existing is not None:
        log.info("Beleg %s… ist bereits bekannt (%s)", sha256[:12], existing.id)
        return existing, True

    path = storage_path(settings, user_id, sha256, _extension_for(upload))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)

    attachment = Attachment(
        user_id=user_id,
        file_path=str(path),
        sha256=sha256,
        mime_type=upload.content_type,
        ocr_status=OCR_PENDING,
    )
    session.add(attachment)

    try:
        await session.commit()
    except IntegrityError:
        # Zwei gleichzeitige Uploads derselben Datei. Der Unique-Constraint
        # auf sha256 hat gewonnen; die Datei auf der Platte ist byte-gleich
        # und bleibt einfach liegen.
        await session.rollback()
        duplicate = await find_by_sha256(session, user_id, sha256)
        if duplicate is None:
            raise
        log.info("Wettlauf beim Upload von %s…, gebe %s zurück", sha256[:12], duplicate.id)
        return duplicate, True

    await session.refresh(attachment)
    return attachment, False


async def find_by_id(
    session: AsyncSession, attachment_id: uuid.UUID, user_id: uuid.UUID
) -> Attachment | None:
    """Ein **eigener** Beleg, oder ``None``.

    Der Eigentümer steht in der Abfrage. Ein Beleg zeigt Uhrzeit, Filiale und
    die letzten Kartenziffern — das ist die Sorte Datensatz, bei der ein
    vergessener Filter unmittelbar wehtut.
    """
    return await session.scalar(
        select(Attachment).where(
            Attachment.id == attachment_id, Attachment.user_id == user_id
        )
    )


async def unbooked(
    session: AsyncSession, user_id: uuid.UUID, limit: int = 50
) -> list[Attachment]:
    """Belege, zu denen noch keine Buchung existiert — die Prüf-Warteschlange.

    Sortiert: was das OCR unsicher fand, zuerst; danach die neuesten. Sobald
    eine echte Engine läuft, wandert damit oben hin, was Aufmerksamkeit
    braucht, statt nur das Jüngste.
    """
    result = await session.scalars(
        select(Attachment)
        .where(Attachment.user_id == user_id, Attachment.transaction_id.is_(None))
        .order_by(
            (Attachment.ocr_status == OCR_NEEDS_REVIEW).desc(),
            Attachment.created_at.desc(),
            Attachment.id.desc(),
        )
        .limit(limit)
    )
    return list(result)


async def booked_transaction(session: AsyncSession, attachment: Attachment) -> Transaction | None:
    """Die Buchung zu einem Beleg, falls schon gebucht.

    Die Prüfseite zeigt damit an, dass es hier nichts mehr zu tun gibt, statt
    ein Formular anzubieten, dessen Absenden nur 200 statt 201 liefern würde.
    """
    if attachment.transaction_id is None:
        return None
    return await session.scalar(
        select(Transaction).where(Transaction.id == attachment.transaction_id)
    )
