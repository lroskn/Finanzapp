from __future__ import annotations

import uuid
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, ForeignKey, Integer, Numeric, Text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.uuid7 import uuid7

if TYPE_CHECKING:
    from app.models.transaction import Transaction


class LineItem(Base):
    __tablename__ = "line_items"

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid7)

    transaction_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("transactions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    name: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Die einzige Nicht-Integer-Zahl im Datenmodell: Mengen haben echte
    # Bruchteile (0.375 kg). Preise daneben bleiben Cent-Integer.
    qty: Mapped[Decimal | None] = mapped_column(Numeric(10, 3), nullable=True)

    unit_price_cents: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    total_cents: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    position: Mapped[int | None] = mapped_column(Integer, nullable=True)

    transaction: Mapped["Transaction"] = relationship(back_populates="line_items")

    def __repr__(self) -> str:  # pragma: no cover - Debug-Hilfe
        return f"<LineItem {self.id} {self.name!r} {self.total_cents}c>"
