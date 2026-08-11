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

from app import i18n
from app.config import Settings, get_settings
from app.db.session import get_session
from app.models.user import User
from app.services import sessions as session_service
from app.services import users as user_service

log = logging.getLogger(__name__)

# auto_error=False: FastAPI soll bei fehlendem Header nicht selbst antworten,
# damit fehlender und falscher Token dieselbe 401 mit WWW-Authenticate liefern.
_bearer = HTTPBearer(auto_error=False, description="Persönlicher Bearer-Token")

def _unauthorized(request: Request) -> HTTPException:
    """Die 401 in der Sprache, die der Aufrufer wahrscheinlich versteht.

    Hier gibt es noch keinen Benutzer und damit auch kein ``users.language``;
    übrig bleibt der ``Accept-Language``-Header. Für einen Browser ist das
    genau richtig, für ein Skript ohne Header fällt es auf Deutsch zurück.
    Eine Ausnahme von der Regel „die Sprache hängt am Konto" — sie muss es
    sein, denn die Regel setzt ein Konto voraus.
    """
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=i18n.t(
            "error.not_authenticated", i18n.negotiate(request.headers.get("accept-language"))
        ),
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


async def current_user(
    request: Request, user: Annotated[User | None, Depends(resolve_user)]
) -> User:
    """Wie ``resolve_user``, aber mit 401 statt ``None``."""
    if user is None:
        raise _unauthorized(request)
    return user


async def current_language(user: Annotated[User, Depends(current_user)]) -> str:
    """Die Oberflächensprache des Aufrufers, als einfacher String.

    Warum eine eigene Dependency und nicht ``user.language`` im Handler: ein
    ``session.rollback()`` — etwa nach der IntegrityError beim doppelten Teilen —
    lässt alle geladenen Objekte verfallen. Der nächste Zugriff auf ein Attribut
    will es nachladen, und in einer async-Session ist ein implizites Nachladen
    ein ``MissingGreenlet`` statt eines Wertes. Ausgerechnet in dem Zweig, der
    die Fehlermeldung baut, wäre das ein Fehler beim Melden eines Fehlers.

    Dependencies laufen **vor** dem Handler, also solange die Zeile frisch ist.
    Danach ist es ein ``str`` und die Session kann damit machen, was sie will.
    """
    return i18n.normalize(user.language)


CurrentUser = Annotated[User, Depends(current_user)]
CurrentLanguage = Annotated[str, Depends(current_language)]
OptionalUser = Annotated[User | None, Depends(resolve_user)]
