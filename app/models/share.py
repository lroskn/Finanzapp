"""Geteilte Kosten: wer schuldet wem wie viel, wegen welcher Buchung.

Eine Buchung gehört immer genau einer Person und zählt vollständig in deren
Auswertung. Das Teilen ändert daran nichts — es legt **daneben** einen
Schuldposten an. Der Grund ist der gleiche wie bei ``line_items.category``:
eine erfasste Buchung ist ein abgeschlossener Datensatz, und was jemand
später mit jemandem ausmacht, darf die eigene Ausgabenhistorie nicht
rückwirkend umschreiben.

Der Betrag steht **in Cent und vorzeichenbehaftet**, aus Sicht des
Buchungsbesitzers:

* positiv — der Gegenpart schuldet dem Besitzer (er hat ausgelegt)
* negativ — der Besitzer schuldet dem Gegenpart (der andere hat ausgelegt)

Gespeichert wird der Betrag, nicht die Regel. ``mode`` hält nur fest, welcher
Knopf gedrückt wurde, damit die Oberfläche „50/50" schreiben kann statt
„12,34 EUR". Eine spätere Aufteilung 30/70 ist damit reine Oberfläche und
braucht keine Migration.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.db.uuid7 import uuid7

if TYPE_CHECKING:
    from app.models.line_item import LineItem
    from app.models.transaction import Transaction
    from app.models.user import User

# Welcher Knopf gedrückt wurde. Reine Anzeigeinformation.
MODE_EVEN = "even"  # 50/50 — der Gegenpart schuldet die Hälfte
MODE_FULL = "full"  # der Gegenpart schuldet alles
MODE_REVERSE = "reverse"  # umgekehrt: der Besitzer schuldet dem Gegenpart alles

MODES: frozenset[str] = frozenset({MODE_EVEN, MODE_FULL, MODE_REVERSE})


class ExpenseShare(TimestampMixin, Base):
    __tablename__ = "expense_shares"
    __table_args__ = (
        # Eine Buchung wird mit einer Person höchstens einmal geteilt. Ein
        # zweiter Anteil wäre keine Korrektur, sondern eine stille Verdopplung
        # der Schuld.
        UniqueConstraint("transaction_id", "counterpart_id", name="uq_expense_shares_tx_cp"),
        # Mit sich selbst teilen ergibt einen Saldo von null gegen sich selbst
        # und zwei Zeilen in jeder Liste.
        CheckConstraint("owner_id <> counterpart_id", name="owner_ne_counterpart"),
        # Ein Anteil über 0 Cent ist keine Abmachung, sondern Rauschen in der
        # Saldenliste.
        CheckConstraint("amount_cents <> 0", name="amount_not_zero"),
        # Der Saldo-Blick geht immer über ein Paar von Personen.
        Index("ix_expense_shares_owner_counterpart", "owner_id", "counterpart_id"),
        Index("ix_expense_shares_counterpart_owner", "counterpart_id", "owner_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid7)

    transaction_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("transactions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Spiegelt ``transactions.user_id``. Redundant, aber die Saldenabfrage
    # läuft damit über einen Index statt über einen Join, und der Wert kann
    # nicht auseinanderlaufen: es gibt keinen Weg, den Besitzer einer Buchung
    # nachträglich zu ändern. ``PATCH /api/expenses/{id}`` gibt es seit
    # August 2026 — ``user_id`` steht aber bewusst **nicht** in
    # ``ExpenseUpdate``, und genau deshalb bleibt diese Spiegelung sicher.
    # Wer den Eigentümer änderbar macht, muss sie hier mitziehen.
    owner_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    counterpart_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )

    # Vorzeichenbehaftet aus Sicht des Besitzers — siehe Modulkopf.
    amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    mode: Mapped[str] = mapped_column(Text, nullable=False)

    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Gesetzt, sobald einer von beiden den Posten als beglichen markiert.
    # Wer das war, steht in settled_by — sonst ist hinterher nicht klar, ob
    # der Schuldner gezahlt oder der Gläubiger verzichtet hat.
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    settled_by_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    transaction: Mapped["Transaction"] = relationship(
        back_populates="shares", lazy="selectin"
    )
    owner: Mapped["User"] = relationship(foreign_keys=[owner_id], lazy="selectin")
    counterpart: Mapped["User"] = relationship(foreign_keys=[counterpart_id], lazy="selectin")
    items: Mapped[list["ExpenseShareItem"]] = relationship(
        back_populates="share",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    @property
    def is_settled(self) -> bool:
        return self.settled_at is not None

    @property
    def is_partial(self) -> bool:
        """Ob sich der Anteil nur auf einen Teil der Buchung bezieht.

        Bei einer ganz geteilten Buchung stehen hier zwar auch Elementzeilen —
        aber eben alle. Erst wenn welche fehlen, ist die Auskunft „3 von 8
        Elementen" eine Information und keine Umständlichkeit.
        """
        if not self.items:
            return False
        return len(self.items) < sum(
            1 for item in self.transaction.line_items if item.has_amount
        )

    def signed_for(self, user_id: uuid.UUID) -> int:
        """Der Betrag aus Sicht von ``user_id``: positiv = bekommt Geld.

        Der gespeicherte Wert steht aus Sicht des Besitzers. Für den Gegenpart
        dreht sich das Vorzeichen — und genau diese Drehung an einer einzigen
        Stelle zu haben, ist der Punkt dieser Methode.
        """
        if user_id == self.owner_id:
            return self.amount_cents
        if user_id == self.counterpart_id:
            return -self.amount_cents
        raise ValueError(f"{user_id} ist an diesem Anteil nicht beteiligt")

    def __repr__(self) -> str:  # pragma: no cover - Debug-Hilfe
        return f"<ExpenseShare {self.id} {self.amount_cents}c {self.mode}>"


class ExpenseShareItem(Base):
    """Ein einzelnes geteiltes Element einer Buchung.

    Ein Anteil kann sich auf die ganze Buchung beziehen oder nur auf einige
    ihrer Elemente („den Wein zahlen wir zusammen, den Rest nicht"). Beides
    landet hier: sobald an der Buchung überhaupt Elemente hängen, wird der
    Anteil auf sie **verteilt**, auch wenn alle gemeint waren.

    Der Grund ist die Auswertung. Sie schlüsselt eine Kategorie in
    Warengruppen auf, und diese Aufschlüsselung muss auf die Segmentsumme
    aufgehen (CLAUDE.md, „Kategorie im Ring, Warengruppe im Fenster"). Stünde
    der abgegebene Betrag nur an der Buchung, fehlte den Warengruppen genau
    dieser Betrag und die Liste zeigte mehr an, als der Ring behauptet.

    Deshalb gilt: ``sum(items.amount_cents) == share.amount_cents``, sobald es
    überhaupt Elementzeilen gibt. Verteilt wird in
    ``app/services/shares.py:distribute()``.
    """

    __tablename__ = "expense_share_items"
    __table_args__ = (
        UniqueConstraint("share_id", "line_item_id", name="uq_share_items_share_line"),
        Index("ix_expense_share_items_share_id", "share_id"),
        Index("ix_expense_share_items_line_item_id", "line_item_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid7)

    share_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("expense_shares.id", ondelete="CASCADE"),
        nullable=False,
    )
    line_item_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("line_items.id", ondelete="CASCADE"),
        nullable=False,
    )

    # Vorzeichenbehaftet aus Sicht des Besitzers, genau wie am Anteil selbst.
    # Anders als dort ist 0 erlaubt: die Verteilung eines Anteils auf viele
    # Elemente darf für ein Ein-Cent-Element null ergeben.
    amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)

    share: Mapped["ExpenseShare"] = relationship(back_populates="items")
    line_item: Mapped["LineItem"] = relationship(lazy="selectin")

    def __repr__(self) -> str:  # pragma: no cover - Debug-Hilfe
        return f"<ExpenseShareItem {self.id} {self.amount_cents}c>"
