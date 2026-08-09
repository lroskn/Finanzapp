"""Beleg-Retention: nur die neuesten N Bilder bleiben auf der Platte.

Die Regeln, in dieser Reihenfolge:

1. Das Fenster der geschonten Belege umfasst die ``keep_count`` **neuesten
   Attachments dieses Benutzers, die noch eine Datei haben** — unabhängig vom
   Status. Gezählt wird je Benutzer, nicht über die ganze Tabelle: sonst
   räumte reger Betrieb des einen die Belege des anderen weg, obwohl der seit
   Wochen nichts hochgeladen hat.
2. Von den älteren wird gelöscht, was in ``DELETABLE_OCR_STATUSES`` steht.
3. ``pending`` und ``needs_review`` werden nie gelöscht, egal wie alt.

Aus 1 und 3 folgt, dass zeitweise mehr als ``keep_count`` Dateien auf der
Platte liegen können — nämlich dann, wenn geschützte Belege das Fenster
belegen. Das ist gewollt: ein nicht verarbeiteter Beleg darf nicht
verschwinden, nur weil neuere dazukamen.

Gelöscht wird ausschließlich die Datei. Die DB-Zeile bleibt, ``file_path``
wird NULL, ``file_deleted_at`` wird gesetzt. ``ocr_raw``, ``sha256`` und die
zugehörigen line_items sind dauerhaft.
"""

from __future__ import annotations

import contextlib
import logging
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.base import utcnow
from app.db.session import get_sessionmaker
from app.models.attachment import (
    OCR_DONE,
    OCR_NEEDS_REVIEW,
    OCR_PENDING,
    Attachment,
)

log = logging.getLogger(__name__)

# Nur fertig verarbeitete Belege dürfen von der Platte. Wer echtes OCR
# einhängt, das andere Endzustände produziert, erweitert diese Menge.
# Absichtlich NICHT enthalten: 'skipped' (NoopOCR) und 'failed' — beides
# heißt, dass aus dem Bild noch nichts gewonnen wurde.
DELETABLE_OCR_STATUSES: frozenset[str] = frozenset({OCR_DONE})

# Nur zur Dokumentation und für Tests: diese beiden dürfen nie in
# DELETABLE_OCR_STATUSES landen.
PROTECTED_OCR_STATUSES: frozenset[str] = frozenset({OCR_PENDING, OCR_NEEDS_REVIEW})

assert not (DELETABLE_OCR_STATUSES & PROTECTED_OCR_STATUSES), (
    "Geschützte OCR-Status dürfen nicht löschbar sein"
)


async def cleanup_receipt_files(
    session: AsyncSession, user_id: uuid.UUID, keep_count: int | None = None
) -> list[uuid.UUID]:
    """Räumt alte Belegbilder **eines Benutzers** ab.

    Gibt die IDs der geleerten Attachments zurück.
    """
    if keep_count is None:
        keep_count = get_settings().receipt_keep_count

    # Fenster über ALLE Attachments mit Datei, nicht nur die löschbaren —
    # sonst würde ein geschützter Beleg das Fenster nicht mitbelegen und der
    # Cleanup ließe dauerhaft mehr Dateien liegen als gedacht.
    older_than_window = (
        select(Attachment.id)
        .where(Attachment.user_id == user_id, Attachment.file_path.is_not(None))
        .order_by(Attachment.created_at.desc(), Attachment.id.desc())
        .offset(keep_count)
        .subquery()
    )

    candidates = await session.scalars(
        select(Attachment).where(
            Attachment.user_id == user_id,
            Attachment.id.in_(select(older_than_window.c.id)),
            Attachment.ocr_status.in_(DELETABLE_OCR_STATUSES),
        )
    )

    cleared: list[uuid.UUID] = []
    for attachment in candidates:
        if attachment.file_path:
            _unlink(Path(attachment.file_path))
        attachment.file_path = None
        attachment.file_deleted_at = utcnow()
        cleared.append(attachment.id)

    if cleared:
        await session.commit()
        log.info("Retention: %d Belegbilder von der Platte entfernt", len(cleared))

    return cleared


def _unlink(path: Path) -> None:
    """Löscht die Datei und räumt leergewordene YYYY/MM-Ordner mit ab."""
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        # Die DB-Zeile trotzdem als geleert markieren: eine Datei, die wir
        # nicht loswerden, ist besser als ein file_path, der ins Leere zeigt.
        log.warning("Konnte %s nicht löschen: %s", path, exc)
        return

    # rmdir wirft, solange noch etwas drin liegt — genau das ist die Prüfung.
    # Drei Ebenen, seit der Benutzer mit im Pfad steht: <user>/YYYY/MM.
    for parent in (path.parent, path.parent.parent, path.parent.parent.parent):
        with contextlib.suppress(OSError):
            parent.rmdir()


async def cleanup_receipt_files_task(
    user_id: uuid.UUID, keep_count: int | None = None
) -> None:
    """BackgroundTask-Einstieg: öffnet eine eigene Session.

    Die Request-Session ist zum Ausführungszeitpunkt bereits geschlossen.
    """
    async with get_sessionmaker()() as session:
        await cleanup_receipt_files(session, user_id, keep_count)
