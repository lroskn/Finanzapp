"""Hintergrundverarbeitung für Belege.

Läuft aktuell über FastAPI ``BackgroundTasks``, also im selben Prozess nach
dem Senden der Antwort. Die Funktionen hier nehmen bewusst nur IDs entgegen
und öffnen ihre eigene Session — damit sind sie unverändert von einem echten
Worker (Celery, arq, eigener Prozess) aufrufbar, sobald einer da ist.
"""

from __future__ import annotations

import logging
import uuid
from pathlib import Path

from sqlalchemy import select

from app.db.session import get_sessionmaker
from app.models.attachment import OCR_FAILED, Attachment
from app.ocr.base import get_ocr_engine

log = logging.getLogger(__name__)


async def process_attachment(attachment_id: uuid.UUID) -> None:
    """Schickt einen Beleg durch die aktive OCR-Engine und schreibt das Ergebnis."""
    sessionmaker = get_sessionmaker()

    async with sessionmaker() as session:
        attachment = await session.scalar(
            select(Attachment).where(Attachment.id == attachment_id)
        )
        if attachment is None:
            log.warning("Attachment %s existiert nicht mehr, überspringe OCR", attachment_id)
            return
        if attachment.file_path is None:
            log.warning("Attachment %s hat keine Datei mehr, überspringe OCR", attachment_id)
            return

        engine = get_ocr_engine()
        try:
            result = await engine.extract(
                file_path=Path(attachment.file_path),
                mime_type=attachment.mime_type,
            )
        except Exception:  # noqa: BLE001 - ein Engine-Fehler darf den Beleg nicht verlieren
            log.exception("OCR für Attachment %s fehlgeschlagen", attachment_id)
            attachment.ocr_status = OCR_FAILED
            attachment.ocr_model = engine.name
            await session.commit()
            return

        attachment.ocr_status = result.status
        attachment.ocr_raw = result.raw
        attachment.ocr_model = result.model or engine.name
        await session.commit()

        log.info("Attachment %s: ocr_status=%s (%s)", attachment_id, result.status, engine.name)
