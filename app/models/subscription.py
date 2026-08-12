"""Abos: die Regel, aus der wiederkehrende Buchungen entstehen.

Ein Abo ist **keine Buchung**, sondern die Vorschrift, nach der welche
angelegt werden. Was daraus entsteht, ist eine ganz normale Zeile in
``transactions`` mit ``source='subscription'`` — dieselbe Naht, an der schon
``manual`` und ``receipt`` hängen. Der Gewinn steckt in der bestehenden
Dedup-Klammer ``UNIQUE (user_id, source, external_id)``: mit
``external_id = '<abo_id>:<fälligkeitsdatum>'`` ist eine doppelte Buchung
strukturell unmöglich, egal wie oft der Nachhol-Lauf startet.

**Die Fälligkeiten stehen bewusst nicht in der Tabelle.** Es gibt kein
``next_due``, das man fortschreiben müsste. Was fällig ist, ergibt sich aus
der Regel und aus dem, was schon gebucht wurde — dieselbe Entscheidung wie
beim Zeilenparser (CLAUDE.md, „Nichts wird gespeichert, jeder Aufruf rechnet
neu"). Ein gespeicherter Zeiger wäre ein zweiter Zustand, der nach jedem
Ausfall, jeder Korrektur und jedem rückwirkenden Enddatum falsch stehen kann.

**Der Betrag darf positiv sein.** Ein Abo ist die Vorschrift für etwas
Wiederkehrendes, nicht zwingend für eine Ausgabe: ein monatliches Gehalt ist
derselbe Mechanismus mit umgekehrtem Vorzeichen. Nur null ist verboten, weil
eine Regel, die nichts bucht, keine Regel ist.

**Preisänderungen brauchen keine Historie.** Wer den Betrag ändert, ändert ihn
für kommende Fälligkeiten; die bereits erzeugten Buchungen bleiben stehen, wie
sie waren. Das ist dieselbe Regel wie bei ``line_items.category``: eine
Buchung ist ein abgeschlossener Datensatz und darf sich nicht rückwirkend
ändern, weil jemand später die Vorlage angefasst hat. Die Buchungen **sind**
die Preishistorie.

**Gekündigt wird über ``ends_on``, nicht über Löschen.** Das Abo bleibt
stehen und erklärt, warum da vierzehn Monate lang 12,99 € standen. Weil
``ends_on`` auch rückwirkend gesetzt werden darf — man merkt ja oft erst
später, dass man zu spät gekündigt hat —, müssen dabei bereits erzeugte
Buchungen wieder verschwinden. Was das darf und was nicht, steht in
``app/services/subscriptions.py``; die Grenze ist, dass die App nur
zurücknimmt, was sie **selbst** behauptet hat.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.db.uuid7 import uuid7

if TYPE_CHECKING:
    from app.models.user import User

# Der Rhythmus. Wie bei ``share.MODES`` und den Statuswerten bewusst Text in
# der DB und eine Menge in Python: ein vierter Wert soll kein ALTER TYPE und
# keine Migration brauchen.
UNIT_WEEK = "week"
UNIT_MONTH = "month"
UNIT_YEAR = "year"

UNITS: frozenset[str] = frozenset({UNIT_WEEK, UNIT_MONTH, UNIT_YEAR})


class Subscription(TimestampMixin, Base):
    __tablename__ = "subscriptions"
    __table_args__ = (
        # Eine Regel, die 0 Cent bucht, erzeugt nur Rauschen in jeder Liste.
        CheckConstraint("amount_cents <> 0", name="amount_not_zero"),
        # ``interval_count = 0`` wäre eine Endlosschleife im Fälligkeitslauf,
        # negativ eine, die rückwärts läuft.
        CheckConstraint("interval_count > 0", name="interval_count_positive"),
        CheckConstraint(
            "anchor_day IS NULL OR (anchor_day BETWEEN 1 AND 31)", name="anchor_day_range"
        ),
        CheckConstraint(
            "anchor_month IS NULL OR (anchor_month BETWEEN 1 AND 12)",
            name="anchor_month_range",
        ),
        # Ein Ende vor dem Anfang hieße: dieses Abo hat nie etwas gebucht und
        # wird es nie. Das ist kein Zustand, das ist ein Tippfehler.
        CheckConstraint("ends_on IS NULL OR ends_on >= starts_on", name="ends_after_start"),
        # Bewusst **kein** CHECK darauf, dass Gegenpart und Modus zusammen
        # gesetzt sind. ``share_counterpart_id`` ist ``ON DELETE SET NULL``:
        # wird der Gegenpart gelöscht, macht Postgres daraus ein UPDATE auf
        # diese Zeile — und ein solcher CHECK ließe das UPDATE scheitern und
        # damit die ganze Benutzerlöschung, an einer Tabelle, die damit nichts
        # zu tun hat. Die Paarung prüft deshalb das Schema an der API-Grenze,
        # und ``shares_automatically`` verlangt ohnehin beides: ein
        # zurückgebliebener Modus ohne Gegenpart teilt einfach nicht mehr.
        #
        # Mit sich selbst teilen ergibt einen Saldo von null gegen sich selbst.
        # Dieselbe Bremse wie an ``expense_shares``, nur eine Ebene früher:
        # hier fällt sie beim Anlegen des Abos auf und nicht erst, wenn die
        # erste Fälligkeit gebucht werden soll.
        CheckConstraint(
            "share_counterpart_id IS NULL OR share_counterpart_id <> user_id",
            name="share_counterpart_not_self",
        ),
        # Der Nachhol-Lauf fragt genau das ab: „was ist bei diesem Benutzer
        # aktiv?"
        Index("ix_subscriptions_user_id_active", "user_id", "active"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid7)

    # Wie überall NOT NULL: ein Abo ohne Eigentümer würde in keiner Liste
    # auftauchen und trotzdem monatlich buchen.
    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )

    # Der Name des Abos in der Oberfläche („Netflix"). ``merchant`` ist das,
    # was in die erzeugte Buchung wandert; leer heißt „nimm den Namen". Beides
    # getrennt, weil ein Abo „Handy" heißen darf, während der Händler
    # „Telekom" ist — und die Buchungsliste den Händler zeigt.
    name: Mapped[str] = mapped_column(Text, nullable=False)
    merchant: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Wandert unverändert in die Buchung. ``category`` ist die Kategorie auf
    # Buchungsebene (CLAUDE.md, „Kategorie und Warengruppe") — Warengruppen
    # gibt es hier nicht, ein Abo hat keine Positionen.
    category: Mapped[str | None] = mapped_column(Text, nullable=True)
    payment_method: Mapped[str | None] = mapped_column(Text, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Negativ = Ausgabe, positiv = Einnahme. Immer Cent, nie Float.
    amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, server_default="EUR")

    # --- Der Rhythmus -----------------------------------------------------
    #
    # ``interval_count`` Einheiten Abstand: 3 × month = quartalsweise. Ein
    # eigener Wert dafür ist genau eine Spalte; eine RRULE aus dem iCal-Umfeld
    # wäre eine Abhängigkeit und ein Parser für einen Haushalt mit zehn Abos.
    interval_unit: Mapped[str] = mapped_column(Text, nullable=False)
    interval_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")

    # Der Tag im Monat (1–31) bzw. der Monat im Jahr (1–12). Beide dürfen
    # NULL sein — dann zählt der Tag aus ``starts_on``. Ein Abo am 31. wird in
    # kurzen Monaten auf den letzten Tag geklemmt und rutscht **nicht** in den
    # Folgemonat: sonst läge es in der falschen Spalte der Monatsbalken.
    anchor_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    anchor_month: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Erste mögliche Fälligkeit. Liegt sie in der Vergangenheit, holt der
    # Nachhol-Lauf gedeckelt nach — siehe ``services/subscriptions.py``.
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    # Letzte Fälligkeit, **inklusive**. NULL heißt „läuft weiter".
    ends_on: Mapped[date | None] = mapped_column(Date, nullable=True)

    # Pausiert ≠ gekündigt. ``active=False`` bucht nicht, behält aber alle
    # Daten und den Rhythmus; ``ends_on`` sagt dagegen, dass der Vertrag zu
    # einem Datum geendet hat. Wer eine Pause über ``ends_on`` abbilden wollte,
    # müsste beim Fortsetzen ein zweites Abo anlegen und verlöre die Historie.
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")

    # --- Anteil ------------------------------------------------------------
    #
    # Optionale Vorgabe: jede erzeugte Buchung bekommt diesen Anteil gleich
    # mit. Eine Änderung hier gilt ab der **nächsten** Fälligkeit; bereits
    # angelegte Anteile bleiben, wie sie waren — derselbe Grund wie beim
    # Betrag. ``share_mode`` ist einer aus ``app.models.share.MODES``.
    share_counterpart_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    share_mode: Mapped[str | None] = mapped_column(Text, nullable=True)

    # --- Icon --------------------------------------------------------------
    #
    # Liegt wie die Belege unter ``DATA_DIR``, mit dem Benutzer im Pfad.
    # NULL heißt: die Oberfläche zeichnet eine Buchstabenkachel. ``icon_source``
    # hält fest, woher das Bild kam (Domain oder ``upload``) — sonst ist später
    # nicht mehr unterscheidbar, ob jemand das Logo selbst gewählt hat oder ob
    # es geraten wurde.
    icon_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    icon_source: Mapped[str | None] = mapped_column(Text, nullable=True)

    owner: Mapped["User"] = relationship(foreign_keys=[user_id], lazy="selectin")
    share_counterpart: Mapped["User | None"] = relationship(
        foreign_keys=[share_counterpart_id], lazy="selectin"
    )

    @property
    def booking_merchant(self) -> str:
        """Was als Händler in der Buchung landet."""
        return self.merchant or self.name

    @property
    def shares_automatically(self) -> bool:
        return self.share_counterpart_id is not None and self.share_mode is not None

    def __repr__(self) -> str:  # pragma: no cover - Debug-Hilfe
        return (
            f"<Subscription {self.id} {self.name!r} {self.amount_cents}c "
            f"/{self.interval_count}{self.interval_unit}>"
        )
