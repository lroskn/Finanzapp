"""Anmelden und Abmelden.

Diese beiden Routen sind die einzigen unter ``/api``, die **ohne** Auth
erreichbar sind — anders ginge es nicht, man will sich ja gerade erst
anmelden. Sie hängen deshalb an einem eigenen Router, der nicht unter der
``current_user``-Dependency steht, statt an einer Ausnahme in der Prüfung
selbst. Eine Ausnahmeliste wird irgendwann versehentlich länger.
"""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Request, Response, status

from app import i18n
from app.api.deps import CurrentUser, SessionDep
from app.schemas.auth import LoginRequest, LoginResponse
from app.services import sessions as session_service
from app.services import users as user_service

log = logging.getLogger(__name__)

router = APIRouter(tags=["auth"])


def set_session_cookie(response: Response, raw: str) -> None:
    """Setzt das Sitzungscookie.

    ``secure`` steht bewusst auf ``False``: die App läuft über Tailscale ohne
    TLS, und ein ``Secure``-Cookie würde der Browser über http gar nicht erst
    speichern — die Anmeldung schiene dann grundlos zu scheitern. Wer einen
    TLS-Endpunkt davorsetzt, dreht das hier um.

    ``samesite="lax"`` ist der CSRF-Schutz: fremde Seiten können damit keine
    verändernde Anfrage mit diesem Cookie auslösen.
    """
    response.set_cookie(
        key=session_service.COOKIE_NAME,
        value=raw,
        max_age=int(session_service.SESSION_TTL.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=False,
        path="/",
    )


@router.post("/auth/login", response_model=LoginResponse, summary="Anmelden")
async def login(
    request: Request,
    payload: LoginRequest,
    session: SessionDep,
    response: Response,
    user_agent: Annotated[str | None, Header(alias="User-Agent")] = None,
) -> LoginResponse:
    user = await user_service.authenticate(session, payload.handle, payload.password)
    if user is None:
        # Kein Hinweis darauf, ob der Name existiert. Bei drei Konten im
        # Haushalt ist das kaum Schutz, kostet aber auch nichts.
        log.info("Fehlgeschlagene Anmeldung für %r", payload.handle[:64])
        # Noch kein Benutzer, also auch kein users.language: hier entscheidet
        # ausnahmsweise der Accept-Language-Header. Dieselbe Ausnahme wie bei
        # der 401 in app/api/deps.py und aus demselben Grund.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=i18n.t(
                "error.login_failed", i18n.negotiate(request.headers.get("accept-language"))
            ),
        )

    raw = await session_service.create(session, user, user_agent=user_agent)
    set_session_cookie(response, raw)
    log.info("Anmeldung: %s", user.handle)
    return LoginResponse(
        handle=user.handle, display_name=user.display_name, public_id=user.public_id
    )


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT, summary="Abmelden")
async def logout(request: Request, session: SessionDep, response: Response) -> Response:
    """Beendet die aktuelle Sitzung.

    Ohne Auth-Dependency: ein abgelaufenes oder unbekanntes Cookie soll sich
    trotzdem wegräumen lassen, statt mit 401 hängen zu bleiben.
    """
    await session_service.revoke(session, request.cookies.get(session_service.COOKIE_NAME))
    response.delete_cookie(session_service.COOKIE_NAME, path="/")
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.post(
    "/auth/logout-all",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Auf allen anderen Geräten abmelden",
)
async def logout_all(
    request: Request, user: CurrentUser, session: SessionDep, response: Response
) -> Response:
    """Beendet alle Sitzungen außer der aufrufenden.

    Der API-Token bleibt davon unberührt — den erneuert man getrennt. Sonst
    stünde nach einem verlorenen Telefon auch der Shortcut still, obwohl das
    zwei verschiedene Entscheidungen sind.
    """
    keep = request.cookies.get(session_service.COOKIE_NAME)
    n = await session_service.revoke_all(session, user, keep_raw=keep)
    log.info("%d Sitzungen von %s beendet", n, user.handle)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response
