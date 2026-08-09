"""Auth: zwei Wege zum selben Benutzer.

* **Bearer-Token** — pro Benutzer, unbegrenzt gültig, für iPhone-Shortcuts und
  alles andere ohne Browser. Steht in ``users.api_token``.
* **Session-Cookie** — für den Browser. Die HTML-Seiten sind weiterhin Clients
  der eigenen API; sie schicken jetzt nur das Cookie mit, statt einen Token
  aus dem ``localStorage`` zu holen.

Beide enden bei demselben ``User``-Objekt, und **jede** Abfrage auf Buchungen
und Belege filtert danach. Das ist die Datentrennung: sie hängt nicht an der
Oberfläche, sondern an der Query.

Zu CSRF: das Cookie ist ``SameSite=Lax``. Damit schickt der Browser es bei
fremdinitiierten POST/PUT/DELETE **nicht** mit — genau die Anfragen, die
etwas verändern. Ein Extra-Token wäre eine zweite Schutzschicht für eine App,
die ohnehin nur im Tailnet erreichbar ist; die Lax-Regel ist die tragende.
"""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db.session import get_session
from app.models.user import User
from app.services import sessions as session_service
from app.services import users as user_service

log = logging.getLogger(__name__)

# auto_error=False: FastAPI soll bei fehlendem Header nicht selbst antworten,
# damit fehlender und falscher Token dieselbe 401 mit WWW-Authenticate liefern.
_bearer = HTTPBearer(auto_error=False, description="Persönlicher Bearer-Token")

_UNAUTHORIZED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Nicht angemeldet — Bearer-Token oder gültige Sitzung nötig",
    headers={"WWW-Authenticate": "Bearer"},
)

SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


async def resolve_user(
    request: Request,
    session: SessionDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)] = None,
) -> User | None:
    """Der angemeldete Benutzer, oder ``None``. Wirft nie.

    Reihenfolge: erst der Header, dann das Cookie. Ein mitgeschickter
    Bearer-Token soll gewinnen — sonst bekäme man beim Testen mit einem
    fremden Token still die Daten der eigenen Browsersitzung.
    """
    if credentials is not None and credentials.scheme.lower() == "bearer":
        user = await user_service.by_api_token(session, credentials.credentials)
        if user is not None:
            return user
        # Ein gesetzter, aber falscher Token fällt **nicht** auf das Cookie
        # zurück. Sonst sähe ein kaputter Shortcut wie ein funktionierender
        # aus, solange man nebenbei im Browser angemeldet ist.
        return None

    return await session_service.resolve(session, request.cookies.get(session_service.COOKIE_NAME))


async def current_user(user: Annotated[User | None, Depends(resolve_user)]) -> User:
    """Wie ``resolve_user``, aber mit 401 statt ``None``."""
    if user is None:
        raise _UNAUTHORIZED
    return user


CurrentUser = Annotated[User, Depends(current_user)]
OptionalUser = Annotated[User | None, Depends(resolve_user)]
