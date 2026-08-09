"""Offene Routen: Health-Check und die HTML-Übersicht. Kein Token nötig.

Die Seiten liefern nur Markup aus. Geschrieben — und im Fall der Prüfseite auch
das Belegbild gelesen — wird ausschließlich über ``/api/*`` mit Token; siehe den
Auth-Abschnitt in CLAUDE.md.
"""

from __future__ import annotations

import logging
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import text

from app.api.deps import SessionDep
from app.money import format_cents, format_percent, format_qty
from app.services import aliases as alias_service
from app.services import categories as category_service
from app.services import expenses as expense_service
from app.services import receipts as receipt_service
from app.services import reporting as reporting_service

log = logging.getLogger(__name__)

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATE_DIR))
templates.env.filters["cents"] = format_cents
templates.env.filters["qty"] = format_qty
templates.env.filters["pct"] = format_percent

router = APIRouter(tags=["public"])

INDEX_LIMIT = 50

# Die URL spricht deutsch wie /neu und /pruefen, der Code englisch wie überall
# sonst. Übersetzt wird an genau dieser Stelle und nirgends sonst.
PERIOD_KINDS = {"jahr": reporting_service.KIND_YEAR, "monat": reporting_service.KIND_MONTH}


@router.get("/health", summary="Liveness inklusive DB-Ping")
async def health(session: SessionDep, response: Response) -> dict[str, str]:
    """Fragt die Datenbank tatsächlich an.

    Ein Health-Check, der nur "ok" zurückgibt, meldet grün, während die App
    keine einzige Buchung schreiben kann. Deshalb ein echtes SELECT.
    """
    try:
        await session.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 - Ursache ist hier egal, Zustand nicht
        log.warning("Health-Check fehlgeschlagen: %s", exc)
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "degraded", "database": "unreachable"}

    return {"status": "ok", "database": "ok"}


@router.get(
    "/",
    response_class=HTMLResponse,
    include_in_schema=False,
    summary="Übersicht der letzten Buchungen",
)
async def index(request: Request, session: SessionDep) -> HTMLResponse:
    transactions = await expense_service.recent_expenses(session, limit=INDEX_LIMIT)
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={"transactions": transactions, "page": "index"},
    )


@router.get(
    "/auswertung",
    response_class=HTMLResponse,
    include_in_schema=False,
    summary="Einnahmen und Ausgaben nach Monat und Jahr",
)
async def auswertung(
    request: Request,
    session: SessionDep,
    zeitraum: str = "monat",
    p: str | None = None,
) -> HTMLResponse:
    """Reine Anzeige, offen wie ``/`` — sie zeigt nichts, was die Buchungsliste
    nicht ohnehin zeigt, nur zusammengezählt.

    Unbrauchbare Parameter fallen still auf den laufenden Monat zurück; ein 422
    für ein vertipptes ``?p=`` hälfe niemandem. Gerechnet wird in
    ``app/services/reporting.py`` — hier steht keine Businesslogik.
    """
    kind = PERIOD_KINDS.get(zeitraum.lower(), reporting_service.KIND_MONTH)
    report = await reporting_service.build_report(session, kind=kind, key=p)

    return templates.TemplateResponse(
        request=request,
        name="auswertung.html",
        context={
            "report": report,
            # Zurück in die URL-Sprache, damit die Blätter-Links den gewählten
            # Zeitraum behalten.
            "zeitraum": "jahr" if report.period.kind == reporting_service.KIND_YEAR else "monat",
            "ring_circumference": round(reporting_service.RING_CIRCUMFERENCE, 2),
            "report_tz": reporting_service.REPORT_TZ_NAME,
            "LABEL_NO_ITEMS": reporting_service.LABEL_NO_ITEMS,
            "LABEL_NO_GROUP": reporting_service.LABEL_NO_GROUP,
            "page": "auswertung",
        },
    )


@router.get(
    "/neu",
    response_class=HTMLResponse,
    include_in_schema=False,
    summary="Formular für Buchung und Belegupload",
)
async def neu(request: Request, session: SessionDep) -> HTMLResponse:
    """Reines Formular. Die Seite ist offen wie ``/``, aber sie kann nichts:
    Angelegt wird ausschließlich über ``/api/*``, und dafür braucht der Browser
    den Token, den der Benutzer selbst hinterlegt.

    Die DB wird nur für das Kategorienvokabular gelesen — reine Anzeige, kein
    zweiter Schreibweg.
    """
    return templates.TemplateResponse(
        request=request,
        name="erfassen.html",
        context={
            "transaction_categories": await category_service.transaction_categories(session),
            "merchant_categories": category_service.MERCHANT_CATEGORIES,
            "page": "neu",
        },
    )


@router.get(
    "/pruefen",
    response_class=HTMLResponse,
    include_in_schema=False,
    summary="Warteschlange der ungebuchten Belege",
)
async def pruefen(request: Request, session: SessionDep) -> HTMLResponse:
    attachments = await receipt_service.unbooked(session, limit=INDEX_LIMIT)
    return templates.TemplateResponse(
        request=request,
        name="pruefen.html",
        context={"attachments": attachments, "page": "pruefen"},
    )


@router.get(
    "/pruefen/{attachment_id}",
    response_class=HTMLResponse,
    include_in_schema=False,
    summary="Einen Beleg prüfen und buchen",
)
async def pruefen_detail(
    request: Request, session: SessionDep, attachment_id: uuid.UUID
) -> HTMLResponse:
    attachment = await receipt_service.find_by_id(session, attachment_id)
    if attachment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Beleg nicht gefunden")

    booked = await receipt_service.booked_transaction(session, attachment)

    return templates.TemplateResponse(
        request=request,
        name="pruefen_detail.html",
        context={
            "attachment": attachment,
            "booked": booked,
            # Füttert die datalist. Kein Pflichtvokabular, nur was schon da ist —
            # eine Kategorienverwaltung ist in CLAUDE.md ausdrücklich ausgeschlossen.
            # `categories` sind die **Warengruppen** der einzelnen Positionen (Käse).
            "categories": await alias_service.known_categories(session),
            # …und das hier die **Kategorien** ganzer Buchungen (Lebensmittel).
            # Zwei Vokabulare, die nie ein Topf werden dürfen — Begründung in
            # app/services/categories.py.
            "transaction_categories": await category_service.transaction_categories(session),
            "merchant_categories": category_service.MERCHANT_CATEGORIES,
            "page": "pruefen",
        },
    )
