"""Initiales Schema: transactions, line_items, attachments

Revision ID: 0001
Revises:
Create Date: 2026-08-04

Handgeschrieben, nicht autogeneriert — die Initial-Migration soll lesbar sein
und die Absicht hinter den Constraints zeigen.
"""

from __future__ import annotations

from typing import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "transactions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("booked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("merchant", sa.Text(), nullable=True),
        # BIGINT: Cent-Integer. Negativ = Ausgabe.
        sa.Column("amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="EUR", nullable=False),
        sa.Column("category", sa.Text(), nullable=True),
        sa.Column("payment_method", sa.Text(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), server_default="confirmed", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_transactions"),
        # external_id ist NULL-bar; NULL kollidiert in Postgres nicht mit sich
        # selbst, Buchungen ohne Idempotency-Key bleiben also beliebig oft anlegbar.
        sa.UniqueConstraint("source", "external_id", name="uq_transactions_source_external_id"),
    )
    op.create_index("ix_transactions_booked_at", "transactions", ["booked_at"])
    op.create_index("ix_transactions_status", "transactions", ["status"])
    op.create_index("ix_transactions_source", "transactions", ["source"])

    op.create_table(
        "line_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("transaction_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.Text(), nullable=True),
        # Mengen dürfen Bruchteile haben, Preise nicht.
        sa.Column("qty", sa.Numeric(precision=10, scale=3), nullable=True),
        sa.Column("unit_price_cents", sa.BigInteger(), nullable=True),
        sa.Column("total_cents", sa.BigInteger(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_line_items"),
        sa.ForeignKeyConstraint(
            ["transaction_id"],
            ["transactions.id"],
            name="fk_line_items_transaction_id_transactions",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_line_items_transaction_id", "line_items", ["transaction_id"])

    op.create_table(
        "attachments",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        # NULL-bar: der Beleg kann vor der Buchung da sein.
        sa.Column("transaction_id", postgresql.UUID(as_uuid=True), nullable=True),
        # file_path wird NULL, sobald die Retention die Datei löscht;
        # file_deleted_at hält den Zeitpunkt fest. Die Zeile bleibt bestehen.
        sa.Column("file_path", sa.Text(), nullable=True),
        sa.Column("file_deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("mime_type", sa.Text(), nullable=True),
        sa.Column("ocr_raw", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("ocr_model", sa.Text(), nullable=True),
        sa.Column("ocr_status", sa.Text(), server_default="pending", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_attachments"),
        sa.ForeignKeyConstraint(
            ["transaction_id"],
            ["transactions.id"],
            name="fk_attachments_transaction_id_transactions",
            ondelete="SET NULL",
        ),
        # Die Duplikatserkennung beim Upload hängt an diesem Constraint.
        sa.UniqueConstraint("sha256", name="uq_attachments_sha256"),
    )
    op.create_index("ix_attachments_transaction_id", "attachments", ["transaction_id"])
    # Deckt die Retention-Abfrage ab: nach Status filtern, nach Alter sortieren.
    op.create_index(
        "ix_attachments_ocr_status_created_at", "attachments", ["ocr_status", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_attachments_ocr_status_created_at", table_name="attachments")
    op.drop_index("ix_attachments_transaction_id", table_name="attachments")
    op.drop_table("attachments")

    op.drop_index("ix_line_items_transaction_id", table_name="line_items")
    op.drop_table("line_items")

    op.drop_index("ix_transactions_source", table_name="transactions")
    op.drop_index("ix_transactions_status", table_name="transactions")
    op.drop_index("ix_transactions_booked_at", table_name="transactions")
    op.drop_table("transactions")
