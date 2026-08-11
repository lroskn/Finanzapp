"""Geteilte Elemente: expense_share_items

Revision ID: 0007
Revises: 0006
Create Date: 2026-08-11

Bis hierher war ein Anteil eine einzige Zahl neben der Buchung. Jetzt darf
er sagen, **woraus** er sich zusammensetzt: eine Zeile je geteiltem Element
mit dem Cent-Betrag, der davon auf den Gegenpart entfällt.

Zwei Eigenschaften, die den Aufbau erklären:

* ``amount_cents`` steht wie beim Anteil selbst **vorzeichenbehaftet aus
  Sicht des Buchungsbesitzers**, und die Summe aller Zeilen eines Anteils
  ist genau ``expense_shares.amount_cents``. Ohne diese Klammer ginge die
  Aufschlüsselung der Auswertung nicht mehr auf die Segmentsumme auf.
* Kein ``CHECK (amount_cents <> 0)`` wie beim Anteil: die Verteilung eines
  Anteils auf viele Elemente darf eine einzelne Nullzeile ergeben (ein
  Element über 1 Cent, hälftig geteilt). Der Anteil als Ganzes bleibt
  ungleich null, und das ist die Bedingung, die etwas bedeutet.

``ON DELETE CASCADE`` an beiden Enden: verschwindet der Anteil, verschwindet
seine Aufschlüsselung; verschwindet die Buchung, verschwinden ohnehin beide.
"""

from __future__ import annotations

from typing import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "expense_share_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "share_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("expense_shares.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "line_item_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("line_items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("amount_cents", sa.BigInteger(), nullable=False),
        # Ein Element steckt in einem Anteil höchstens einmal — zwei Zeilen
        # wären eine stille Verdopplung, genau wie zwei Anteile derselben
        # Buchung mit derselben Person.
        sa.UniqueConstraint("share_id", "line_item_id", name="uq_share_items_share_line"),
    )
    op.create_index("ix_expense_share_items_share_id", "expense_share_items", ["share_id"])
    # Der Lesepfad der Auswertung geht vom Element aus: „wie viel von dieser
    # Position habe ich abgegeben?"
    op.create_index(
        "ix_expense_share_items_line_item_id", "expense_share_items", ["line_item_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_expense_share_items_line_item_id", table_name="expense_share_items")
    op.drop_index("ix_expense_share_items_share_id", table_name="expense_share_items")
    op.drop_table("expense_share_items")
