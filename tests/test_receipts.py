"""POST /api/receipts — Duplikaterkennung per sha256 und Beleg-Retention."""

from __future__ import annotations

import hashlib
from datetime import timedelta
from pathlib import Path

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import utcnow
from app.models.attachment import (
    OCR_DONE,
    OCR_NEEDS_REVIEW,
    OCR_PENDING,
    OCR_SKIPPED,
    Attachment,
)
from app.services.retention import DELETABLE_OCR_STATUSES, cleanup_receipt_files
from tests.conftest import AUTH, owner_id

# Ein minimales, aber echtes PNG (1×1 px) — kein Textblob, damit der
# Content-Type nicht gelogen ist.
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
    "890000000a49444154789c6300010000050001" "0d0a2db4" "0000000049454e44ae426082"
)


def _png(marker: bytes = b"") -> bytes:
    """Variante mit angehängten Bytes → anderer sha256, gleiches Format."""
    return PNG + marker


async def _count(session: AsyncSession) -> int:
    return int(await session.scalar(select(func.count()).select_from(Attachment)) or 0)


async def test_upload_gibt_202_und_pending(client: AsyncClient) -> None:
    response = await client.post(
        "/api/receipts", files={"file": ("bon.png", PNG, "image/png")}, headers=AUTH
    )

    assert response.status_code == 202
    attachment = response.json()["attachments"][0]
    # Die Antwort geht raus, bevor die Verarbeitung läuft.
    assert attachment["ocr_status"] == OCR_PENDING
    assert attachment["duplicate"] is False
    assert attachment["sha256"] == hashlib.sha256(PNG).hexdigest()
    assert attachment["id"]


async def test_datei_landet_unter_benutzer_jahr_monat_hash(
    client: AsyncClient, data_dir: Path, session
) -> None:
    """Der Benutzer steht mit im Pfad.

    Ohne ihn schrieben zwei Personen, die denselben Bon fotografieren, in
    dieselbe Datei — und die Retention der einen löschte das Bild der anderen.
    """
    response = await client.post(
        "/api/receipts", files={"file": ("bon.png", PNG, "image/png")}, headers=AUTH
    )
    path = Path(response.json()["attachments"][0]["file_path"])

    now = utcnow()
    user_id = await owner_id(session)
    assert path.parent == data_dir / "receipts" / str(user_id) / f"{now:%Y}" / f"{now:%m}"
    assert path.name == f"{hashlib.sha256(PNG).hexdigest()}.png"
    assert path.read_bytes() == PNG


async def test_gleicher_inhalt_wird_dedupliziert(
    client: AsyncClient, session: AsyncSession
) -> None:
    first = await client.post(
        "/api/receipts", files={"file": ("bon.png", PNG, "image/png")}, headers=AUTH
    )
    # Anderer Dateiname, gleicher Inhalt — der Hash entscheidet, nicht der Name.
    second = await client.post(
        "/api/receipts", files={"file": ("ganz-anders.png", PNG, "image/png")}, headers=AUTH
    )

    assert second.status_code == 202
    a1 = first.json()["attachments"][0]
    a2 = second.json()["attachments"][0]

    assert a2["duplicate"] is True
    assert a2["id"] == a1["id"]
    assert a2["sha256"] == a1["sha256"]
    assert await _count(session) == 1


async def test_anderer_inhalt_ist_neuer_beleg(
    client: AsyncClient, session: AsyncSession
) -> None:
    for name in ("a", "b"):
        await client.post(
            "/api/receipts",
            files={"file": (f"{name}.png", _png(name.encode()), "image/png")},
            headers=AUTH,
        )
    assert await _count(session) == 2


async def test_mehrere_dateien_in_einem_request(
    client: AsyncClient, session: AsyncSession
) -> None:
    files = [
        ("file", ("bon1.png", _png(b"1"), "image/png")),
        ("file", ("bon2.png", _png(b"2"), "image/png")),
        ("file", ("bon3.png", _png(b"3"), "image/png")),
    ]
    response = await client.post("/api/receipts", files=files, headers=AUTH)

    assert response.status_code == 202
    assert len(response.json()["attachments"]) == 3
    assert await _count(session) == 3


async def test_noop_ocr_setzt_skipped(client: AsyncClient, session: AsyncSession) -> None:
    """Der BackgroundTask läuft auch über den ASGI-Transport."""
    response = await client.post(
        "/api/receipts", files={"file": ("bon.png", PNG, "image/png")}, headers=AUTH
    )
    assert response.json()["attachments"][0]["ocr_status"] == OCR_PENDING

    attachment = await session.scalar(select(Attachment))
    await session.refresh(attachment)
    assert attachment.ocr_status == OCR_SKIPPED
    assert attachment.ocr_model == "noop"


# --- Retention ----------------------------------------------------------------


async def _seed(session: AsyncSession, data_dir: Path, status: str, age_minutes: int) -> Attachment:
    """Legt Attachment plus echte Datei an. Höheres age = älter."""
    marker = f"{status}-{age_minutes}".encode()
    sha = hashlib.sha256(marker).hexdigest()

    user_id = await owner_id(session)
    path = data_dir / "receipts" / str(user_id) / "2026" / "01" / f"{sha}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(marker)

    attachment = Attachment(
        user_id=user_id,
        file_path=str(path),
        sha256=sha,
        mime_type="image/png",
        ocr_status=status,
        created_at=utcnow() - timedelta(minutes=age_minutes),
    )
    session.add(attachment)
    await session.commit()
    return attachment


async def test_skipped_ist_nicht_loeschbar() -> None:
    """NoopOCR setzt 'skipped'. Solange nichts erkannt wurde, bleibt das Bild.

    Wenn diese Zusicherung fällt, muss die Doku in CLAUDE.md mitgeändert werden.
    """
    assert DELETABLE_OCR_STATUSES == {OCR_DONE}
    assert OCR_SKIPPED not in DELETABLE_OCR_STATUSES
    assert OCR_PENDING not in DELETABLE_OCR_STATUSES
    assert OCR_NEEDS_REVIEW not in DELETABLE_OCR_STATUSES


async def test_retention_behaelt_die_neuesten(
    session: AsyncSession, data_dir: Path
) -> None:
    # 5 Stück, alle 'done', unterschiedlich alt.
    seeded = [await _seed(session, data_dir, OCR_DONE, age) for age in (50, 40, 30, 20, 10)]

    cleared = await cleanup_receipt_files(session, await owner_id(session), keep_count=3)

    assert len(cleared) == 2
    for attachment in seeded:
        await session.refresh(attachment)

    # Die drei jüngsten (age 30, 20, 10) behalten ihre Datei.
    for attachment in seeded[2:]:
        assert attachment.file_path is not None
        assert Path(attachment.file_path).exists()
        assert attachment.file_deleted_at is None

    # Die zwei ältesten (age 50, 40) verlieren nur die Datei.
    for attachment in seeded[:2]:
        assert attachment.file_path is None
        assert attachment.file_deleted_at is not None
        # Die Zeile bleibt — sha256 ist dauerhaft.
        assert attachment.sha256


async def test_retention_ruehrt_pending_und_needs_review_nicht_an(
    session: AsyncSession, data_dir: Path
) -> None:
    alt_pending = await _seed(session, data_dir, OCR_PENDING, 100)
    alt_review = await _seed(session, data_dir, OCR_NEEDS_REVIEW, 90)
    alt_done = await _seed(session, data_dir, OCR_DONE, 80)
    neu = await _seed(session, data_dir, OCR_DONE, 10)

    cleared = await cleanup_receipt_files(session, await owner_id(session), keep_count=1)

    # Nur das alte 'done' fliegt, obwohl die geschützten deutlich älter sind.
    assert cleared == [alt_done.id]

    for attachment in (alt_pending, alt_review, neu):
        await session.refresh(attachment)
        assert attachment.file_path is not None
        assert Path(attachment.file_path).exists()


async def test_retention_ist_idempotent(session: AsyncSession, data_dir: Path) -> None:
    for age in (30, 20, 10):
        await _seed(session, data_dir, OCR_DONE, age)

    first = await cleanup_receipt_files(session, await owner_id(session), keep_count=1)
    second = await cleanup_receipt_files(session, await owner_id(session), keep_count=1)

    assert len(first) == 2
    # Beim zweiten Lauf gibt es nichts mehr zu tun: file_path ist bereits NULL.
    assert second == []


async def test_retention_ueberlebt_fehlende_datei(
    session: AsyncSession, data_dir: Path
) -> None:
    """Wenn jemand von Hand aufgeräumt hat, darf der Cleanup nicht scheitern."""
    alt = await _seed(session, data_dir, OCR_DONE, 30)
    await _seed(session, data_dir, OCR_DONE, 10)
    Path(alt.file_path).unlink()

    cleared = await cleanup_receipt_files(session, await owner_id(session), keep_count=1)

    assert cleared == [alt.id]
    await session.refresh(alt)
    assert alt.file_path is None
    assert alt.file_deleted_at is not None
