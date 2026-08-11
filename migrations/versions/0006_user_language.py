"""Oberflächensprache je Benutzer: users.language

Revision ID: 0006
Revises: 0005
Create Date: 2026-08-09

Eine Spalte, ein Default, keine Datenwanderung. Der Bestand bekommt ``de`` —
das ist die Sprache, in der die App bis hierher lief, und alles andere wäre
eine stille Umstellung für Leute, die nichts geändert haben.

``server_default`` bleibt **dauerhaft** stehen und wird nicht nach dem
Backfill entfernt: ``app/users.py`` legt Konten über die CLI an, und ein
Konto ohne Sprache ist dort ein realistischer Fall. Der Default in der DB ist
billiger als ein NULL-Zweig in jedem Lesepfad.

Kein Postgres-Enum, sondern Text — dieselbe Regel wie bei den Statuswerten in
CLAUDE.md: die Menge der Sprachen ändert sich noch, und eine Migration auf
einem Enum ist unangenehm. Gültig ist, was ``app/i18n.LANGUAGES`` kennt; ein
unbekannter Wert fällt beim Lesen still auf Deutsch zurück
(``i18n.normalize``), statt eine Seite abzuräumen.
"""

from __future__ import annotations

from typing import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "language",
            sa.Text(),
            nullable=False,
            server_default="de",
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "language")
