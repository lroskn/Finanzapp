"""Kategorienvokabular je Benutzer: user_categories

Revision ID: 0010
Revises: 0009
Create Date: 2026-08-12

Die ``datalist`` der Kategorien zeigte bis hierher ``BASE_CATEGORIES`` aus dem
Code **plus jede Kategorie, die irgendein Konto auf diesem Host vergeben
hatte**. Das war zweimal falsch: eine fehlende ``WHERE user_id``-Klausel, und
eine deutsche Startliste, die auf einer spanischen Oberfläche dazu einlädt,
dasselbe Fach ein zweites Mal unter anderem Namen anzulegen.

Ab hier gehört das Vokabular jemandem. Der **Seed unten ist einmalig**: die
bestehenden Konten bekommen den Stand, mit dem sie bisher gearbeitet haben,
neue fangen leer an und tippen ihre Fächer selbst.

Drei Dinge zur Bauart:

* **Die Startliste steht als Literal in dieser Datei.** Ein Import aus
  ``app/services/categories.py`` wäre kürzer und falsch: eine Migration
  beschreibt einen Stand der Vergangenheit, und wer die Konstante dort später
  anfasst, änderte sonst rückwirkend, was hier einmal geschrieben wurde.
* **Der Seed nimmt die vergebenen Kategorien mit.** Wer ``Taschengeld``
  eingetippt hat, soll es nach der Migration weiter vorgeschlagen bekommen.
  Streng genommen wäre das entbehrlich — die zweite Quelle in
  ``transaction_categories()`` liefert es ohnehin —, aber die Zeile hier
  überlebt das Löschen der letzten Buchung dieser Kategorie, und genau das ist
  der Sinn eines Vokabulars.
* **Kein Fremdschlüssel auf ``transactions.category``.** Die Spalte bleibt
  Freitext und eine Kopie. Einen Eintrag hier zu löschen darf keine Buchung
  anfassen — dieselbe Regel wie zwischen Wörterbuch und ``line_items``.

``downgrade`` wirft die Tabelle weg. Kein Datenverlust, der zählt: der Inhalt
ist die Vereinigung aus einer Konstante im Code und dem, was ohnehin an den
Buchungen steht.
"""

from __future__ import annotations

from typing import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Der Stand von ``categories.BASE_CATEGORIES`` am 12.08.2026. Bewusst kopiert,
# siehe Docstring.
SEED: tuple[str, ...] = (
    "Drogerie",
    "Freizeit",
    "Gesundheit",
    "Haushalt",
    "Kleidung",
    "Lebensmittel",
    "Restaurant",
    "Technik",
    "Transport",
)


def upgrade() -> None:
    op.create_table(
        "user_categories",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("user_id", "name", name="uq_user_categories_user_name"),
    )

    # Startbestand ∪ tatsächlich vergebene, je Benutzer. ``gen_random_uuid()``
    # statt uuid7 aus ``app/db/uuid7.py``: hier zählt nur die Eindeutigkeit,
    # und ein Import der App in eine Migration ist genau die Kopplung, die die
    # kopierte SEED-Liste oben vermeidet. pgcrypto ist in Postgres 13+ Kern.
    op.execute(
        sa.text(
            """
            INSERT INTO user_categories (id, user_id, name)
            SELECT gen_random_uuid(), v.user_id, v.name
            FROM (
                SELECT u.id AS user_id, k.name
                FROM users u
                CROSS JOIN unnest(CAST(:seed AS text[])) AS k(name)

                UNION

                SELECT t.user_id, t.category
                FROM transactions t
                WHERE t.category IS NOT NULL AND t.category <> ''
            ) v
            ON CONFLICT (user_id, name) DO NOTHING
            """
        ).bindparams(seed=list(SEED))
    )


def downgrade() -> None:
    op.drop_table("user_categories")
