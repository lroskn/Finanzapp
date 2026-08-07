"""pg_trgm für den unscharfen Wörterbuch-Lookup

Revision ID: 0003
Revises: 0002
Create Date: 2026-08-07

Nur die Extension, kein Index. Das Wörterbuch bleibt auf Jahre eine Tabelle
mit ein paar hundert bis wenigen tausend Zeilen; ein GIN-Index auf etwas, das
in eine Handvoll Pages passt, wäre Zierde. Wenn die Sortierung nach
``similarity()`` je spürbar wird, kommt er nach:

    CREATE INDEX ix_product_aliases_raw_name_trgm
        ON product_aliases USING gin (raw_name gin_trgm_ops);

pg_trgm ist seit Postgres 13 als "trusted" markiert, der Datenbank-Eigentümer
darf es also ohne Superuser anlegen.
"""

from __future__ import annotations

from typing import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")


def downgrade() -> None:
    # Nichts sonst im Schema hängt daran; Indizes auf gin_trgm_ops gibt es
    # bewusst keine, sonst müssten die hier zuerst fallen.
    op.execute("DROP EXTENSION IF EXISTS pg_trgm")
