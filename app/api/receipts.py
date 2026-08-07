from __future__ import annotations

import uuid
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, File, HTTPException, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import SessionDep, SettingsDep
from app.models.attachment import Attachment
from app.ocr.tasks import process_attachment
from app.schemas.expense import ExpenseOut
from app.schemas.receipt import AttachmentOut, ReceiptBookingCreate, ReceiptUploadResponse
from app.services import booking as booking_service
from app.services import receipts as service
from app.services.retention import cleanup_receipt_files_task

router = APIRouter(tags=["receipts"])


@router.post(
    "/receipts",
    response_model=ReceiptUploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Belegbilder hochladen",
    description=(
        "Nimmt ein oder mehrere Bilder im Feld 'file' entgegen und antwortet sofort "
        "mit 202. Die OCR-Verarbeitung und der Retention-Cleanup laufen im "
        "Hintergrund, nachdem die Antwort raus ist."
    ),
)
async def upload_receipts(
    session: SessionDep,
    settings: SettingsDep,
    background_tasks: BackgroundTasks,
    file: Annotated[list[UploadFile], File(description="Ein oder mehrere Belegbilder")],
) -> ReceiptUploadResponse:
    if not file:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Mindestens eine Datei im Feld 'file' erforderlich",
        )

    results: list[AttachmentOut] = []
    for upload in file:
        attachment, is_duplicate = await service.store_upload(session, upload, settings)

        out = AttachmentOut.model_validate(attachment)
        out.duplicate = is_duplicate
        results.append(out)

        # Duplikate nicht erneut durch die Engine schicken — das Ergebnis
        # wäre dasselbe und würde ein bestehendes ocr_raw überschreiben.
        if not is_duplicate:
            background_tasks.add_task(process_attachment, attachment.id)

    # Läuft nach der Antwort, deshalb kostet der Cleanup den Upload keine Zeit.
    background_tasks.add_task(cleanup_receipt_files_task)

    return ReceiptUploadResponse(attachments=results)


async def _load_attachment(session: AsyncSession, attachment_id: uuid.UUID) -> Attachment:
    attachment = await service.find_by_id(session, attachment_id)
    if attachment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Beleg nicht gefunden"
        )
    return attachment


@router.get(
    "/receipts/{attachment_id}/image",
    summary="Belegbild ausliefern",
    description=(
        "Liegt hinter dem Token wie alle /api-Routen. Die Prüfseite holt das "
        "Bild deshalb per fetch und hängt es als Blob ins <img> — ein direktes "
        "src-Attribut kann keinen Authorization-Header mitschicken."
    ),
    responses={
        404: {"description": "Beleg unbekannt, oder das Bild wurde von der Retention geräumt"}
    },
    response_class=FileResponse,
)
async def receipt_image(attachment_id: uuid.UUID, session: SessionDep) -> FileResponse:
    attachment = await _load_attachment(session, attachment_id)

    if attachment.file_path is None:
        # Die Zeile lebt weiter, nur die Datei ist weg. Das ist der Normalfall
        # für alte Belege und kein Fehler im engeren Sinn.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Bild wurde bereits von der Platte geräumt",
        )

    path = Path(attachment.file_path)
    if not path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Bilddatei fehlt auf der Platte",
        )

    return FileResponse(
        path,
        media_type=attachment.mime_type or "application/octet-stream",
        # inline statt Download, damit der Blob im <img> landet.
        content_disposition_type="inline",
    )


@router.post(
    "/receipts/{attachment_id}/booking",
    response_model=ExpenseOut,
    status_code=status.HTTP_201_CREATED,
    summary="Geprüften Beleg buchen",
    description=(
        "Legt die Buchung zum Beleg an, verknüpft beide und setzt "
        "`ocr_status='done'` — in dieser App heißt das 'von einem Menschen "
        "geprüft'. Der sha256 des Bildes ist die external_id, ein zweites "
        "Absenden liefert deshalb 200 mit der bestehenden Buchung."
    ),
    responses={
        200: {"description": "Beleg war bereits gebucht, bestehende Buchung"},
        404: {"description": "Beleg nicht gefunden"},
        422: {"description": "Positionen summieren sich nicht auf den Belegbetrag"},
    },
)
async def book_receipt(
    attachment_id: uuid.UUID,
    payload: ReceiptBookingCreate,
    session: SessionDep,
    response: Response,
    background_tasks: BackgroundTasks,
) -> ExpenseOut:
    attachment = await _load_attachment(session, attachment_id)

    try:
        transaction, created = await booking_service.book_receipt(session, attachment, payload)
    except booking_service.SumMismatch as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    if created:
        # Erst jetzt ist der Beleg löschbar, also lohnt der Cleanup überhaupt.
        background_tasks.add_task(cleanup_receipt_files_task)

    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return ExpenseOut.model_validate(transaction)
