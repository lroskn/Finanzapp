"""Zeitzone je Benutzer: users.timezone

Revision ID: 0011
Revises: 0010
Create Date: 2026-08-12

Eine Spalte, ein Default, keine Datenwanderung — dieselbe Bauart wie 0006
(``users.language``), und aus denselben Gründen.

Der Bestand bekommt ``Europe/Berlin``. Das ist **nicht** irgendein Default,
sondern genau die Zone, die bis hierher als ``reporting.REPORT_TZ`` fest im
Code stand: ein Konto, das nie etwas einstellt, verhält sich danach exakt wie
vorher. Alles andere wäre eine stille Umstellung der Monatsgrenzen für
jemanden, der nichts geändert hat — und Monatsgrenzen zu verschieben heißt,
dass jede Auswertung der Vergangenheit andere Zahlen zeigt.

``server_default`` bleibt dauerhaft stehen: ``app/users.py`` legt Konten über
die CLI an, und ein Konto ohne Zone ist dort ein realistischer Fall. Der
Default in der DB ist billiger als ein NULL-Zweig in jedem Lesepfad.

Kein Postgres-Enum und kein CHECK gegen die Zonendatenbank: die IANA-Liste
ändert sich mehrmals im Jahr, und ein CHECK darauf wäre eine Migration bei
jedem tzdata-Update. Gültig ist, was ``zoneinfo`` kennt; ein unbekannter Wert
fällt beim Lesen still auf Europe/Berlin zurück
(``app/services/timezones.py:normalize``).

**An den Zeitstempeln selbst ändert sich nichts.** Sie sind und bleiben
TIMESTAMPTZ in UTC — diese Spalte entscheidet nur, wie sie gelesen werden.
"""

from __future__ import annotations

from typing import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("timezone", sa.Text(), nullable=False, server_default="Europe/Berlin"),
    )


def downgrade() -> None:
    op.drop_column("users", "timezone")
