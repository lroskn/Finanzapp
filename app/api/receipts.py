from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, File, HTTPException, UploadFile, status

from app.api.deps import SessionDep, SettingsDep
from app.ocr.tasks import process_attachment
from app.schemas.receipt import AttachmentOut, ReceiptUploadResponse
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
