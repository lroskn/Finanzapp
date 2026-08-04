"""Offene Routen: Health-Check und die HTML-Übersicht. Kein Token nötig."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Response, status
from sqlalchemy import text

from app.api.deps import SessionDep

log = logging.getLogger(__name__)

router = APIRouter(tags=["public"])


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
