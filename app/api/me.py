"""Das eigene Konto: Token, Benutzer-ID, Sitzungen, Passwort.

Speist das Einstellungen-Fenster. Alles hier bezieht sich ausschließlich auf
den angemeldeten Benutzer — es gibt keinen Endpunkt, der ein *fremdes* Konto
ausliest, auch nicht lesend. Die einzige Information, die je über einen
anderen Benutzer herausgeht, ist sein Anzeigename, und zwar nur an jemanden,
der bereits dessen Benutzer-ID kennt (siehe ``app/api/shares.py``).
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, status

from app.api.deps import CurrentUser, SessionDep
from app.models.user import UNUSABLE_PASSWORD
from app.schemas.auth import MeOut, PasswordChange, SessionOut, TokenOut
from app.services import sessions as session_service
from app.services import users as user_service

router = APIRouter(tags=["me"])


@router.get("/me", response_model=MeOut, summary="Eigenes Konto samt API-Token")
async def read_me(user: CurrentUser) -> MeOut:
    return MeOut(
        id=user.id,
        handle=user.handle,
        display_name=user.display_name,
        public_id=user.public_id,
        api_token=user.api_token,
        api_token_created_at=user.api_token_created_at,
        has_password=user.password_hash != UNUSABLE_PASSWORD,
    )


@router.post("/me/token", response_model=TokenOut, summary="API-Token erneuern")
async def rotate_token(user: CurrentUser, session: SessionDep) -> TokenOut:
    """Erzeugt einen neuen Token. Der alte gilt sofort nicht mehr —
    eingerichtete Shortcuts müssen danach neu befüllt werden."""
    await user_service.rotate_token(session, user)
    return TokenOut(api_token=user.api_token, api_token_created_at=user.api_token_created_at)


@router.get("/me/sessions", response_model=list[SessionOut], summary="Eigene Sitzungen")
async def list_sessions(
    request: Request, user: CurrentUser, session: SessionDep
) -> list[SessionOut]:
    raw = request.cookies.get(session_service.COOKIE_NAME)
    rows = await session_service.list_for(session, user)
    return [
        SessionOut(
            id=row.id,
            user_agent=row.user_agent,
            created_at=row.created_at,
            last_seen_at=row.last_seen_at,
            expires_at=row.expires_at,
            current=session_service.is_current(row, raw),
        )
        for row in rows
    ]


@router.post(
    "/me/password",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Passwort ändern",
)
async def change_password(
    payload: PasswordChange, user: CurrentUser, session: SessionDep
) -> None:
    """Braucht das alte Passwort — auch wenn man bereits angemeldet ist.

    Der Grund ist ein unbeaufsichtigter Browser: ohne diese Abfrage übernimmt
    jeder, der eine offene Sitzung vorfindet, das Konto dauerhaft.
    """
    if not user_service.verify_password(payload.current_password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Aktuelles Passwort falsch"
        )

    await user_service.set_password(session, user, payload.new_password)
