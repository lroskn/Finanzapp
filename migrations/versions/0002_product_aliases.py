"""Wörterbuch: product_aliases

Revision ID: 0002
Revises: 0001
Create Date: 2026-08-07

Handgeschrieben wie 0001. Die beiden partiellen Unique-Indizes sind der Kern
dieser Migration und der Grund, warum sie nicht autogeneriert ist.
"""

from __future__ import annotations

from typing import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "product_aliases",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        # NULL = gilt bei allen Händlern.
        sa.Column("merchant", sa.Text(), nullable=True),
        # Normalisiert abgelegt, sonst wird der Eintrag nie getroffen.
        sa.Column("raw_name", sa.Text(), nullable=False),
        # NOT NULL: nur klassifizierte Einträge gehören ins Wörterbuch.
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("origin", sa.Text(), server_default="manual", nullable=False),
        # NULL = Vorschlag, noch nicht bestätigt.
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.PrimaryKeyConstraint("id", name="pk_product_aliases"),
    )

    # Ein UniqueConstraint über (merchant, raw_name) würde für die globalen
    # Einträge nicht greifen: merchant ist dort NULL, und NULL kollidiert in
    # Postgres nicht mit sich selbst. Deshalb zwei partielle Indizes, die sich
    # gegenseitig ausschließen und zusammen den ganzen Wertebereich abdecken.
    op.create_index(
        "uq_product_aliases_merchant_raw_name",
        "product_aliases",
        ["merchant", "raw_name"],
        unique=True,
        postgresql_where=sa.text("merchant IS NOT NULL"),
    )
    op.create_index(
        "uq_product_aliases_raw_name",
        "product_aliases",
        ["raw_name"],
        unique=True,
        postgresql_where=sa.text("merchant IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_product_aliases_raw_name", table_name="product_aliases")
    op.drop_index("uq_product_aliases_merchant_raw_name", table_name="product_aliases")
    op.drop_table("product_aliases")
