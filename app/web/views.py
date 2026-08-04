"""Offene Routen: Health-Check und die HTML-Übersicht. Kein Token nötig."""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, Request, Response, status
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import text

from app.api.deps import SessionDep
from app.money import format_cents
from app.services import expenses as expense_service

log = logging.getLogger(__name__)

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATE_DIR))
templates.env.filters["cents"] = format_cents

router = APIRouter(tags=["public"])

INDEX_LIMIT = 50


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
        context={"transactions": transactions},
    )
