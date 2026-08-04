"""Auth: ein statischer Bearer-Token.

Kein OAuth, keine User-Tabelle. Die App steht hinter Tailscale — der Token ist
die zweite Schicht, nicht die einzige.
"""

from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db.session import get_session

# auto_error=False: FastAPI soll bei fehlendem Header nicht selbst antworten,
# damit fehlender und falscher Token dieselbe 401 mit WWW-Authenticate liefern.
_bearer = HTTPBearer(auto_error=False, description="Bearer-Token aus API_TOKEN")

_UNAUTHORIZED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Ungültiger oder fehlender API-Token",
    headers={"WWW-Authenticate": "Bearer"},
)


async def require_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    if not settings.api_token:
        # Fehlkonfiguration, kein Auth-Problem. Als 401 getarnt würde man
        # stundenlang den falschen Fehler suchen.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="API_TOKEN ist nicht gesetzt — die API ist nicht benutzbar.",
        )

    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _UNAUTHORIZED

    # compare_digest statt ==, damit die Laufzeit nicht verrät, wie viele
    # Zeichen am Anfang gestimmt haben.
    if not secrets.compare_digest(credentials.credentials, settings.api_token):
        raise _UNAUTHORIZED


SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
