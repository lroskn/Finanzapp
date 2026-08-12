"""Abos: subscriptions

Revision ID: 0008
Revises: 0007
Create Date: 2026-08-12

Die Regel, aus der wiederkehrende Buchungen entstehen. Was daraus entsteht,
ist eine gewöhnliche Zeile in ``transactions`` mit ``source='subscription'``
und ``external_id='<abo_id>:<fälligkeitsdatum>'`` — deshalb kommt diese
Migration **ohne Änderung an ``transactions``** aus. Die bestehende Klammer
``UNIQUE (user_id, source, external_id)`` trägt die Idempotenz des
Nachhol-Laufs bereits.

Zwei Dinge, die man an dieser Tabelle nicht sucht und die deshalb hier stehen:

* **Keine Spalte für die nächste Fälligkeit.** Was fällig ist, ergibt sich aus
  der Regel und den bereits gebuchten Perioden. Ein gespeicherter Zeiger wäre
  ein zweiter Zustand, der nach jedem Ausfall und jedem rückwirkenden
  Enddatum falsch stünde.
* **Kein CHECK auf ``interval_unit`` und ``share_mode``.** Wie bei den
  Statuswerten und bei ``expense_shares.mode``: Textspalte, die gültigen Werte
  stehen in Python. Ein vierter Rhythmus soll keine Migration kosten.
"""

from __future__ import annotations

from typing import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "subscriptions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("merchant", sa.Text(), nullable=True),
        sa.Column("category", sa.Text(), nullable=True),
        sa.Column("payment_method", sa.Text(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="EUR"),
        sa.Column("interval_unit", sa.Text(), nullable=False),
        sa.Column("interval_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("anchor_day", sa.Integer(), nullable=True),
        sa.Column("anchor_month", sa.Integer(), nullable=True),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ends_on", sa.Date(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column(
            "share_counterpart_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("share_mode", sa.Text(), nullable=True),
        sa.Column("icon_path", sa.Text(), nullable=True),
        sa.Column("icon_source", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        # Kurze Namen: die Konvention aus ``app/db/base.py`` setzt das
        # ``ck_subscriptions_`` davor. Wer hier den vollen Namen schreibt,
        # bekommt ihn doppelt (``ck_subscriptions_ck_subscriptions_…``) und
        # damit eine Abweichung zum Modell, die jeder --autogenerate ab dann
        # als Diff meldet. Genau das ist in 0005 passiert.
        sa.CheckConstraint("amount_cents <> 0", name="amount_not_zero"),
        sa.CheckConstraint("interval_count > 0", name="interval_count_positive"),
        sa.CheckConstraint(
            "anchor_day IS NULL OR (anchor_day BETWEEN 1 AND 31)",
            name="anchor_day_range",
        ),
        sa.CheckConstraint(
            "anchor_month IS NULL OR (anchor_month BETWEEN 1 AND 12)",
            name="anchor_month_range",
        ),
        sa.CheckConstraint("ends_on IS NULL OR ends_on >= starts_on", name="ends_after_start"),
        # Kein CHECK auf die Paarung von Gegenpart und Modus: die FK ist
        # ON DELETE SET NULL, und ein solcher CHECK ließe die Löschung eines
        # Benutzers an dieser Tabelle scheitern. Begründung am Modell.
        sa.CheckConstraint(
            "share_counterpart_id IS NULL OR share_counterpart_id <> user_id",
            name="share_counterpart_not_self",
        ),
    )
    # Die eine Abfrage des Nachhol-Laufs: was ist bei diesem Benutzer aktiv?
    op.create_index("ix_subscriptions_user_id_active", "subscriptions", ["user_id", "active"])


def downgrade() -> None:
    op.drop_index("ix_subscriptions_user_id_active", table_name="subscriptions")
    op.drop_table("subscriptions")
