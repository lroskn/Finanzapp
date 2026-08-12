from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.db.uuid7 import uuid7

if TYPE_CHECKING:
    from app.models.attachment import Attachment
    from app.models.line_item import LineItem
    from app.models.share import ExpenseShare
    from app.models.user import User

# Freitext in der DB, aber praktisch eine Enum. Bewusst kein Postgres-ENUM:
# eine neue Quelle soll kein ALTER TYPE brauchen.
SOURCE_MANUAL = "manual"
# Aus einem Belegbild entstanden. external_id ist dort der sha256 des Bildes,
# damit derselbe Beleg nie zwei Buchungen erzeugt.
SOURCE_RECEIPT = "receipt"
# Von einem Abo erzeugt. external_id ist '<abo_id>:<fälligkeitsdatum>', womit
# die Dedup-Klammer darüber jede doppelte Fälligkeit abfängt — der Nachhol-Lauf
# darf beliebig oft starten. Es gibt bewusst **keine** Spalte
# ``subscription_id``: die Herkunft steht im ``source``-Muster, und eine neue
# Quelle soll das Schema von ``transactions`` nicht anfassen.
SOURCE_SUBSCRIPTION = "subscription"

STATUS_CONFIRMED = "confirmed"
STATUS_PENDING = "pending"


class Transaction(TimestampMixin, Base):
    __tablename__ = "transactions"
    __table_args__ = (
        # Die Deduplizierungs-Klammer. external_id ist NULL-bar, und NULL
        # kollidiert in Postgres nicht mit sich selbst — Buchungen ohne
        # Idempotency-Key sind also beliebig oft anlegbar.
        #
        # user_id gehört seit der Mehrbenutzer-Umstellung mit hinein: zwei
        # Personen im selben Haushalt fotografieren denselben Bon, und der
        # sha256 ist bei beiden derselbe. Ohne den Benutzer im Schlüssel
        # bekäme die zweite Person die Buchung der ersten zurückgeliefert —
        # eine fremde Buchung, quer durch die Datentrennung.
        UniqueConstraint(
            "user_id", "source", "external_id", name="uq_transactions_user_source_external_id"
        ),
        # Jede Liste und jedes Aggregat filtert zuerst auf den Benutzer und
        # sortiert dann nach Datum.
        Index("ix_transactions_user_id_booked_at", "user_id", "booked_at"),
        Index("ix_transactions_booked_at", "booked_at"),
        Index("ix_transactions_status", "status"),
        Index("ix_transactions_source", "source"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid7)

    # Der Eigentümer. NOT NULL, weil eine Buchung ohne Eigentümer in keiner
    # Liste auftauchen würde und trotzdem in der Datenbank läge.
    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )

    booked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    merchant: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Negativ = Ausgabe, positiv = Einnahme/Erstattung. Immer Cent, nie Float.
    amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, server_default="EUR")

    category: Mapped[str | None] = mapped_column(Text, nullable=True)
    payment_method: Mapped[str | None] = mapped_column(Text, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    source: Mapped[str] = mapped_column(Text, nullable=False)
    external_id: Mapped[str | None] = mapped_column(Text, nullable=True)

    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=STATUS_CONFIRMED)

    line_items: Mapped[list["LineItem"]] = relationship(
        back_populates="transaction",
        cascade="all, delete-orphan",
        order_by="LineItem.position",
        lazy="selectin",
    )
    attachments: Mapped[list["Attachment"]] = relationship(
        back_populates="transaction",
        lazy="selectin",
    )
    owner: Mapped["User"] = relationship(lazy="selectin")
    shares: Mapped[list["ExpenseShare"]] = relationship(
        back_populates="transaction",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    def __repr__(self) -> str:  # pragma: no cover - Debug-Hilfe
        return f"<Transaction {self.id} {self.amount_cents}c {self.merchant!r}>"
