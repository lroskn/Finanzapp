from __future__ import annotations

import uuid
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, File, HTTPException, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app import i18n
from app.api.deps import CurrentLanguage, CurrentUser, SessionDep, SettingsDep
from app.models.attachment import Attachment
from app.models.user import User
from app.ocr.tasks import process_attachment
from app.schemas.alias import AliasOut, SuggestionOut
from app.schemas.expense import ExpenseOut
from app.schemas.receipt import (
    AttachmentOut,
    ReceiptBookingCreate,
    ReceiptLineOut,
    ReceiptLinesResponse,
    ReceiptUploadResponse,
)
from app.services import aliases as alias_service
from app.services import booking as booking_service
from app.services import receipts as service
from app.services import receipt_lines as parser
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
    user: CurrentUser,
    lang: CurrentLanguage,
    background_tasks: BackgroundTasks,
    file: Annotated[list[UploadFile], File(description="Ein oder mehrere Belegbilder")],
) -> ReceiptUploadResponse:
    if not file:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=i18n.t("error.file_required", lang),
        )

    results: list[AttachmentOut] = []
    for upload in file:
        attachment, is_duplicate = await service.store_upload(
            session, upload, settings, user_id=user.id
        )

        out = AttachmentOut.model_validate(attachment)
        out.duplicate = is_duplicate
        results.append(out)

        # Duplikate nicht erneut durch die Engine schicken — das Ergebnis
        # wäre dasselbe und würde ein bestehendes ocr_raw überschreiben.
        if not is_duplicate:
            background_tasks.add_task(process_attachment, attachment.id)

    # Läuft nach der Antwort, deshalb kostet der Cleanup den Upload keine Zeit.
    # Je Benutzer: das Aufbewahrungsfenster ist seins, nicht das der Tabelle.
    background_tasks.add_task(cleanup_receipt_files_task, user.id)

    return ReceiptUploadResponse(attachments=results)


async def _load_attachment(
    session: AsyncSession, attachment_id: uuid.UUID, user: User
) -> Attachment:
    """Lädt einen **eigenen** Beleg oder wirft 404.

    Fremd und nicht vorhanden sind von außen dasselbe: eine 403 verriete, dass
    es den Beleg gibt, und ein Beleg zeigt Uhrzeit, Filiale und Kartenziffern.
    """
    attachment = await service.find_by_id(session, attachment_id, user.id)
    if attachment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=i18n.t("error.receipt_not_found", user.language),
        )
    return attachment


@router.get(
    "/receipts/{attachment_id}/image",
    summary="Belegbild ausliefern",
    description=(
        "Liegt hinter der Auth wie alle /api-Routen und zusätzlich hinter dem "
        "Eigentümer: fremde Belege sind nicht abrufbar, auch nicht mit gültiger "
        "Anmeldung."
    ),
    responses={
        404: {"description": "Beleg unbekannt, oder das Bild wurde von der Retention geräumt"}
    },
    response_class=FileResponse,
)
async def receipt_image(
    attachment_id: uuid.UUID, session: SessionDep, user: CurrentUser, lang: CurrentLanguage
) -> FileResponse:
    attachment = await _load_attachment(session, attachment_id, user)

    if attachment.file_path is None:
        # Die Zeile lebt weiter, nur die Datei ist weg. Das ist der Normalfall
        # für alte Belege und kein Fehler im engeren Sinn.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=i18n.t("error.image_purged", lang),
        )

    path = Path(attachment.file_path)
    if not path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=i18n.t("error.image_missing", lang),
        )

    return FileResponse(
        path,
        media_type=attachment.mime_type or "application/octet-stream",
        # inline statt Download, damit der Blob im <img> landet.
        content_disposition_type="inline",
    )


@router.get(
    "/receipts/{attachment_id}/lines",
    response_model=ReceiptLinesResponse,
    summary="Positionsvorschläge aus dem OCR-Ergebnis",
    description=(
        "Rechnet `ocr_raw` in Belegpositionen um und schlägt sie im Wörterbuch "
        "nach. Wird bei jedem Aufruf neu gerechnet und nirgends gespeichert.\n\n"
        "Vorschläge, keine Buchung: die Summenklammer beim Buchen "
        "(`sum(line_items) == amount_cents`, sonst 422) gilt unverändert, ein "
        "Parser, der sich verzählt, kommt also nicht stumm durch."
    ),
    responses={404: {"description": "Beleg nicht gefunden"}},
)
async def receipt_lines(
    attachment_id: uuid.UUID, session: SessionDep, user: CurrentUser
) -> ReceiptLinesResponse:
    attachment = await _load_attachment(session, attachment_id, user)

    parsed = parser.parse_raw(attachment.ocr_raw)
    if parsed is None:
        # Kein OCR gelaufen oder ein Rohformat, das diese Version nicht liest.
        # Beides ist ein gültiger Zustand — die Prüfseite füllt dann von Hand.
        return ReceiptLinesResponse(
            attachment_id=attachment.id, ocr_status=attachment.ocr_status, parsed=False
        )

    # Ein SELECT für den ganzen Beleg statt einer Rundreise pro Zeile. Genau
    # dafür gibt es lookup_many() — die Prüfseite löst hier 8 bis 25 Positionen
    # auf einmal auf.
    found = await alias_service.lookup_many(
        session, [line.raw_name for line in parsed.lines], merchant=parsed.merchant
    )

    lines: list[ReceiptLineOut] = []
    for line in parsed.lines:
        result = found.get(alias_service.normalize(line.raw_name))
        lines.append(
            ReceiptLineOut(
                raw_name=line.raw_name,
                total_cents=line.total_cents,
                credit=line.credit,
                qty=line.qty,
                unit_price_cents=line.unit_price_cents,
                position=line.position,
                # Die Schwelle wird serverseitig angewandt, damit sie nicht in
                # JS ein zweites Mal steht — die Zahl ist gemessen und gehört
                # an die Stelle, an der die Messung dokumentiert ist.
                name_conf=line.name_conf,
                name_uncertain=line.name_conf < parser.NAME_CONF_THRESHOLD,
                # Nur der exakte Treffer setzt die Kategorie. Ein unscharfer
                # bleibt Vorschlag: eine falsche unscharfe Zuordnung
                # kategorisiert still falsch, einen Nicht-Treffer sieht man.
                category=result.exact.category if result and result.exact else None,
                suggestions=[
                    SuggestionOut(alias=AliasOut.model_validate(s.alias), score=s.score)
                    for s in (result.suggestions if result else ())
                ],
            )
        )

    return ReceiptLinesResponse(
        attachment_id=attachment.id,
        ocr_status=attachment.ocr_status,
        parsed=True,
        merchant=parsed.merchant,
        total_cents=parsed.total_cents,
        total_confident=parsed.total_confident,
        slope_deg=parsed.slope_deg,
        lines=lines,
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
    user: CurrentUser,
    lang: CurrentLanguage,
    response: Response,
    background_tasks: BackgroundTasks,
) -> ExpenseOut:
    attachment = await _load_attachment(session, attachment_id, user)

    try:
        transaction, created = await booking_service.book_receipt(session, attachment, payload)
    except booking_service.SumMismatch as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=exc.localized(lang),
        ) from exc

    if created:
        # Erst jetzt ist der Beleg löschbar, also lohnt der Cleanup überhaupt.
        background_tasks.add_task(cleanup_receipt_files_task, user.id)

    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return ExpenseOut.model_validate(transaction)
