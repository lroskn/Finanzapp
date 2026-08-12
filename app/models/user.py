"""Benutzer und ihre Sitzungen.

Drei Geheimnisse hängen an einem Benutzer, und sie werden bewusst
unterschiedlich behandelt:

* **Passwort** — nur als scrypt-Hash. Niemand muss es je wieder lesen.
* **API-Token** — im Klartext. Er ist in den Einstellungen einsehbar, weil er
  in einen iPhone-Shortcut abgetippt wird; ein Hash könnte das nicht leisten.
  Das ist eine bewusste Abwägung: die Datenbank enthält ohnehin sämtliche
  Finanzdaten, gegen die ein Token wenig zusätzliches Gewicht hat. Wer das
  anders sieht, dreht es um und zeigt den Token nur einmal beim Erzeugen.
* **Session-Token** — nur als sha256. Er steht im Cookie des Browsers, wird
  nie angezeigt, und ein gestohlener DB-Dump soll keine Sitzung öffnen.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Index, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, utcnow
from app.db.uuid7 import uuid7
from app.i18n import DEFAULT_LANGUAGE
from app.services.themes import DEFAULT_THEME
from app.services.timezones import DEFAULT_TIMEZONE

if TYPE_CHECKING:
    pass

# Ein Passwort-Hash, der auf keine Eingabe passt. Die Migration setzt ihn für
# den übernommenen Altbestand: der Benutzer existiert, sein API-Token gilt,
# aber anmelden kann er sich erst nach `python -m app.users passwd`.
UNUSABLE_PASSWORD = "!"

# Länge des Klartext-Tokens hinter dem Präfix.
TOKEN_PREFIX_LEN = 8


class User(TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        # Der Präfix ist der Sucheinstieg für die Bearer-Auth: nach ihm wird
        # indiziert gesucht, verglichen wird danach der ganze Token mit
        # compare_digest. Ohne diese Trennung wäre der Vergleich eine
        # B-Tree-Suche über das Geheimnis selbst.
        UniqueConstraint("api_token_prefix", name="uq_users_api_token_prefix"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid7)

    # Anmeldename. Klein geschrieben, damit "Lucas" und "lucas" nicht zwei
    # Konten werden — normalisiert wird in app/services/users.py.
    handle: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    display_name: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Die kurze ID zum Weitergeben (5 Zeichen). Sie ersetzt eine
    # Benutzerliste: wer mit jemandem teilen will, braucht dessen ID von ihm
    # selbst. Eine durchsuchbare Liste aller Konten auf dem Host wäre genau
    # das, was diese App nicht anbieten soll.
    public_id: Mapped[str] = mapped_column(Text, nullable=False, unique=True)

    password_hash: Mapped[str] = mapped_column(Text, nullable=False)

    # Die Oberflächensprache dieses Kontos. Text statt Enum, wie alle
    # Statuswerte in dieser App; gültig ist, was app/i18n kennt, und ein
    # unbekannter Wert fällt beim Lesen still auf Deutsch zurück statt eine
    # Seite abzuräumen. Der server_default trägt Konten, die die CLI anlegt.
    language: Mapped[str] = mapped_column(
        Text, nullable=False, default=DEFAULT_LANGUAGE, server_default=DEFAULT_LANGUAGE
    )

    # Die Zeitzone dieses Kontos. Sie ändert **nichts** an der Speicherung —
    # in der DB steht weiter ausschließlich UTC —, sondern nur daran, wie ein
    # Zeitstempel gelesen wird: in der Anzeige und in den Periodengrenzen der
    # Auswertung. Beides zusammen, nie nur eines; Begründung in
    # app/services/timezones.py.
    #
    # Text statt Enum, wie überall hier, und mit demselben Rückfall: ein
    # unbekannter Wert fällt beim Lesen still auf Europe/Berlin zurück.
    timezone: Mapped[str] = mapped_column(
        Text, nullable=False, default=DEFAULT_TIMEZONE, server_default=DEFAULT_TIMEZONE
    )

    # Das Farbthema. Vier Welten, je hell und dunkel; welche der beiden greift,
    # entscheidet weiter das Betriebssystem. Text statt Enum wie überall hier,
    # und ein unbekannter Wert fällt beim Lesen still auf die Vorgabe zurück —
    # es ist Farbe, kein Betrag.
    theme: Mapped[str] = mapped_column(
        Text, nullable=False, default=DEFAULT_THEME, server_default=DEFAULT_THEME
    )

    api_token: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    api_token_prefix: Mapped[str] = mapped_column(Text, nullable=False)
    api_token_created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )

    sessions: Mapped[list["UserSession"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )

    @property
    def label(self) -> str:
        """Was in der Oberfläche steht, wenn ein Benutzer genannt wird."""
        return self.display_name or self.handle

    def __repr__(self) -> str:  # pragma: no cover - Debug-Hilfe
        return f"<User {self.handle} {self.public_id}>"


class UserSession(Base):
    __tablename__ = "user_sessions"
    __table_args__ = (
        # Abmelden räumt abgelaufene Sitzungen mit ab; die Abfrage geht über
        # genau diese Spalte.
        Index("ix_user_sessions_expires_at", "expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid7)
    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # sha256 des Cookie-Werts, hex. Nie der Wert selbst.
    token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)

    # Nur zur Anzeige in den Einstellungen ("Firefox auf dem Laptop"). Roh vom
    # Client, deshalb im Template escapen und nie auswerten.
    user_agent: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    user: Mapped["User"] = relationship(back_populates="sessions")

    def __repr__(self) -> str:  # pragma: no cover - Debug-Hilfe
        return f"<UserSession {self.id} user={self.user_id}>"
