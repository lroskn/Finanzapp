"""Browser-Sitzungen: ein Cookie, eine Zeile in der DB.

Bewusst kein signiertes, zustandsloses Cookie (JWT o. ä.). Der Unterschied,
der hier zählt: eine Sitzung muss **widerrufbar** sein. „Auf allen Geräten
abmelden" ist bei einem signierten Token ohne Serverzustand nicht machbar,
und genau das will man haben, wenn ein Telefon abhandenkommt.

Der Cookie enthält ein Zufallsgeheimnis, die DB nur dessen sha256. Ein
Datenbank-Dump öffnet damit keine fremde Sitzung. Gehasht wird mit reinem
sha256 und nicht mit scrypt: der Wert ist 32 zufällige Bytes und nicht
erratbar — die Kosten eines langsamen Hashes zahlte man hier bei *jedem*
Seitenaufruf, ohne etwas zu gewinnen.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import utcnow
from app.models.user import User, UserSession

log = logging.getLogger(__name__)

COOKIE_NAME = "finance_session"

SESSION_TTL = timedelta(days=30)

# ``last_seen_at`` wird nicht bei jedem Request geschrieben. Ohne diese
# Drosselung erzeugte jeder Seitenaufruf ein UPDATE — für eine Anzeige, die
# auf die Minute genau niemanden interessiert.
LAST_SEEN_THROTTLE = timedelta(minutes=15)

TOKEN_BYTES = 32


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


async def create(session: AsyncSession, user: User, user_agent: str | None = None) -> str:
    """Legt eine Sitzung an und gibt den **Klartext** für das Cookie zurück.

    Der Rückgabewert ist der einzige Moment, in dem es den Wert im Klartext
    gibt — danach steht in der DB nur noch sein Hash.
    """
    raw = secrets.token_urlsafe(TOKEN_BYTES)
    session.add(
        UserSession(
            user_id=user.id,
            token_hash=_hash(raw),
            # Roher Client-String. Nur zur Anzeige, wird nirgends ausgewertet.
            user_agent=(user_agent or "")[:300] or None,
            expires_at=utcnow() + SESSION_TTL,
        )
    )
    await session.commit()
    return raw


async def resolve(session: AsyncSession, raw: str | None) -> User | None:
    """Benutzer zu einem Cookie-Wert, oder ``None``.

    Abgelaufene Sitzungen werden hier nicht gelöscht, nur ignoriert — das
    Aufräumen hängt am Abmelden und an ``purge_expired``. Ein DELETE im
    Lesepfad machte jeden Seitenaufruf zu einem Schreibzugriff.
    """
    if not raw:
        return None

    row = await session.scalar(
        select(UserSession).where(UserSession.token_hash == _hash(raw))
    )
    if row is None:
        return None

    now = utcnow()
    if row.expires_at <= now:
        return None

    if now - row.last_seen_at > LAST_SEEN_THROTTLE:
        row.last_seen_at = now
        await session.commit()

    return await session.get(User, row.user_id)


async def revoke(session: AsyncSession, raw: str | None) -> None:
    if not raw:
        return
    await session.execute(delete(UserSession).where(UserSession.token_hash == _hash(raw)))
    await session.commit()


async def revoke_all(session: AsyncSession, user: User, keep_raw: str | None = None) -> int:
    """Meldet den Benutzer überall ab. Gibt die Zahl beendeter Sitzungen zurück.

    ``keep_raw`` verschont die aufrufende Sitzung — sonst wirft „überall
    abmelden" einen sofort selbst hinaus, was zwar korrekt, aber selten
    gemeint ist.
    """
    stmt = delete(UserSession).where(UserSession.user_id == user.id)
    if keep_raw:
        stmt = stmt.where(UserSession.token_hash != _hash(keep_raw))

    result = await session.execute(stmt)
    await session.commit()
    return int(result.rowcount or 0)


async def list_for(session: AsyncSession, user: User) -> list[UserSession]:
    result = await session.scalars(
        select(UserSession)
        .where(UserSession.user_id == user.id, UserSession.expires_at > utcnow())
        .order_by(UserSession.last_seen_at.desc())
    )
    return list(result)


async def purge_expired(session: AsyncSession) -> int:
    result = await session.execute(
        delete(UserSession).where(UserSession.expires_at <= utcnow())
    )
    await session.commit()
    return int(result.rowcount or 0)


def is_current(row: UserSession, raw: str | None) -> bool:
    """Ob eine Zeile aus ``list_for`` die gerade benutzte Sitzung ist."""
    return bool(raw) and secrets.compare_digest(row.token_hash, _hash(raw or ""))
