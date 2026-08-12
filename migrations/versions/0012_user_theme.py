"""Farbthema je Benutzer: users.theme

Revision ID: 0012
Revises: 0011
Create Date: 2026-08-12

Eine Spalte, ein Default, keine Datenwanderung — die dritte dieser Art nach
0006 (``language``) und 0011 (``timezone``), und aus denselben Gründen.

Der Bestand bekommt ``nachtblau``: das ist das Aussehen, das diese App bis
hierher als einziges hatte. Ein Konto, das nie etwas einstellt, sieht danach
aus wie vorher.

Kein Postgres-Enum und kein CHECK. Die Menge der Themes ändert sich noch, und
eine Migration auf einem Enum ist unangenehm; gültig ist, was
``app/services/themes.py`` kennt, und ein unbekannter Wert fällt beim Lesen
still auf die Vorgabe zurück. Bei Farbe kostet ein Fehlgriff ohnehin nichts.
"""

from __future__ import annotations

from typing import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("theme", sa.Text(), nullable=False, server_default="nachtblau"),
    )


def downgrade() -> None:
    op.drop_column("users", "theme")
