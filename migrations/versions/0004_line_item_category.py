"""line_items.category — der Wörterbuch-Snapshot

Revision ID: 0004
Revises: 0003
Create Date: 2026-08-07

Beim Bestätigen eines Belegs wird die Kategorie aus ``product_aliases``
hierher **kopiert**, nicht verlinkt. Eine bestätigte Buchung ist ein
abgeschlossener Datensatz; sie darf sich nicht ändern, weil später jemand
einen Wörterbucheintrag korrigiert. Siehe CLAUDE.md, "Keine Fremdschlüssel
zu line_items".

Nullable: Positionen ohne Treffer im Wörterbuch bleiben unkategorisiert, und
Handeingaben über /neu haben ohnehin keine.
"""

from __future__ import annotations

from typing import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("line_items", sa.Column("category", sa.Text(), nullable=True))
    # Deckt die Auswertung "was habe ich für Käse ausgegeben" ab.
    op.create_index("ix_line_items_category", "line_items", ["category"])


def downgrade() -> None:
    op.drop_index("ix_line_items_category", table_name="line_items")
    op.drop_column("line_items", "category")
