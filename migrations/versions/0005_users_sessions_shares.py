"""Mehrbenutzer: users, user_sessions, expense_shares

Revision ID: 0005
Revises: 0004
Create Date: 2026-08-09

Der heikle Teil ist nicht das Anlegen der Tabellen, sondern der Bestand:
``transactions.user_id`` und ``attachments.user_id`` sind NOT NULL, und in der
laufenden Datenbank stehen bereits Buchungen ohne Eigentümer.

Deshalb legt die Migration einen **Bootstrap-Benutzer** an und schlägt ihm
alles Bestehende zu. Sein API-Token ist der Wert aus ``API_TOKEN`` — genau der,
der bisher global galt. Damit funktioniert ein bereits eingerichteter
iPhone-Shortcut nach dem Upgrade unverändert weiter.

Ein Passwort bekommt er hier **nicht**: ``password_hash`` steht auf dem
unbenutzbaren ``!``, das auf keine Eingabe passt. Anmelden geht erst nach

    docker compose exec api python -m app.users passwd <handle>

Das ist Absicht. Ein in einer Migration erzeugtes Standardpasswort landet in
der Historie des Repos und bleibt dort für immer lesbar.

Die beiden Unique-Constraints auf ``transactions`` und ``attachments`` werden
umgebaut statt ergänzt: der Bon-Hash dedupliziert ab jetzt **innerhalb** eines
Benutzers. Global unique hieße, dass die zweite Person im Haushalt denselben
Bon nicht erfassen kann und stattdessen die Buchung der ersten zurückbekommt.
"""

from __future__ import annotations

import os
import secrets
from typing import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Kein 0/O und kein 1/I/L: die ID wird vorgelesen und abgetippt.
PUBLIC_ID_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
PUBLIC_ID_LEN = 5
TOKEN_PREFIX_LEN = 8

BOOTSTRAP_HANDLE = os.environ.get("BOOTSTRAP_USER", "admin").strip().lower() or "admin"


def _public_id() -> str:
    return "".join(secrets.choice(PUBLIC_ID_ALPHABET) for _ in range(PUBLIC_ID_LEN))


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("handle", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("public_id", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("api_token", sa.Text(), nullable=False),
        sa.Column("api_token_prefix", sa.Text(), nullable=False),
        sa.Column(
            "api_token_created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("handle", name="uq_users_handle"),
        sa.UniqueConstraint("public_id", name="uq_users_public_id"),
        sa.UniqueConstraint("api_token", name="uq_users_api_token"),
        sa.UniqueConstraint("api_token_prefix", name="uq_users_api_token_prefix"),
    )

    op.create_table(
        "user_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("token_hash", sa.Text(), nullable=False),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_user_sessions_user_id_users", ondelete="CASCADE"
        ),
        sa.UniqueConstraint("token_hash", name="uq_user_sessions_token_hash"),
    )
    op.create_index("ix_user_sessions_user_id", "user_sessions", ["user_id"])
    op.create_index("ix_user_sessions_expires_at", "user_sessions", ["expires_at"])

    # ---------------------------------------------------------------- Bestand
    op.add_column(
        "transactions",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "attachments",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
    )

    conn = op.get_bind()
    has_data = bool(
        conn.execute(sa.text("SELECT 1 FROM transactions LIMIT 1")).first()
        or conn.execute(sa.text("SELECT 1 FROM attachments LIMIT 1")).first()
    )

    if has_data:
        token = os.environ.get("API_TOKEN", "").strip() or "fin_" + secrets.token_urlsafe(32)
        user_id = conn.execute(
            sa.text(
                """
                INSERT INTO users (
                    id, handle, display_name, public_id, password_hash,
                    api_token, api_token_prefix
                )
                VALUES (
                    gen_random_uuid(), :handle, :display, :public_id, '!',
                    :token, :prefix
                )
                RETURNING id
                """
            ),
            {
                "handle": BOOTSTRAP_HANDLE,
                "display": BOOTSTRAP_HANDLE,
                "public_id": _public_id(),
                "token": token,
                "prefix": token[:TOKEN_PREFIX_LEN],
            },
        ).scalar_one()

        conn.execute(
            sa.text("UPDATE transactions SET user_id = :uid WHERE user_id IS NULL"),
            {"uid": user_id},
        )
        conn.execute(
            sa.text("UPDATE attachments SET user_id = :uid WHERE user_id IS NULL"),
            {"uid": user_id},
        )
        print(  # noqa: T201 - eine Migration, die schweigt, verliert diese Info
            f"\n  Bestand übernommen: Benutzer '{BOOTSTRAP_HANDLE}' angelegt, "
            f"API-Token aus der Umgebung übernommen.\n"
            f"  Passwort setzen mit: python -m app.users passwd {BOOTSTRAP_HANDLE}\n"
        )

    op.alter_column("transactions", "user_id", nullable=False)
    op.alter_column("attachments", "user_id", nullable=False)

    op.create_foreign_key(
        "fk_transactions_user_id_users",
        "transactions",
        "users",
        ["user_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_attachments_user_id_users",
        "attachments",
        "users",
        ["user_id"],
        ["id"],
        ondelete="CASCADE",
    )

    # Dedup-Klammern auf den Benutzer erweitern.
    op.drop_constraint("uq_transactions_source_external_id", "transactions", type_="unique")
    op.create_unique_constraint(
        "uq_transactions_user_source_external_id",
        "transactions",
        ["user_id", "source", "external_id"],
    )
    op.drop_constraint("uq_attachments_sha256", "attachments", type_="unique")
    op.create_unique_constraint(
        "uq_attachments_user_id_sha256", "attachments", ["user_id", "sha256"]
    )

    op.create_index(
        "ix_transactions_user_id_booked_at", "transactions", ["user_id", "booked_at"]
    )
    op.create_index("ix_attachments_user_id_created_at", "attachments", ["user_id", "created_at"])

    # ---------------------------------------------------------------- Teilen
    op.create_table(
        "expense_shares",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("transaction_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("owner_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("counterpart_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("settled_by_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.ForeignKeyConstraint(
            ["transaction_id"],
            ["transactions.id"],
            name="fk_expense_shares_transaction_id_transactions",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"], ["users.id"], name="fk_expense_shares_owner_id_users", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["counterpart_id"],
            ["users.id"],
            name="fk_expense_shares_counterpart_id_users",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["settled_by_id"],
            ["users.id"],
            name="fk_expense_shares_settled_by_id_users",
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint("transaction_id", "counterpart_id", name="uq_expense_shares_tx_cp"),
        sa.CheckConstraint("owner_id <> counterpart_id", name="ck_expense_shares_owner_ne_counterpart"),
        sa.CheckConstraint("amount_cents <> 0", name="ck_expense_shares_amount_not_zero"),
    )
    op.create_index("ix_expense_shares_transaction_id", "expense_shares", ["transaction_id"])
    op.create_index(
        "ix_expense_shares_owner_counterpart", "expense_shares", ["owner_id", "counterpart_id"]
    )
    op.create_index(
        "ix_expense_shares_counterpart_owner", "expense_shares", ["counterpart_id", "owner_id"]
    )


def downgrade() -> None:
    op.drop_table("expense_shares")

    op.drop_index("ix_attachments_user_id_created_at", table_name="attachments")
    op.drop_index("ix_transactions_user_id_booked_at", table_name="transactions")

    op.drop_constraint("uq_attachments_user_id_sha256", "attachments", type_="unique")
    op.create_unique_constraint("uq_attachments_sha256", "attachments", ["sha256"])
    op.drop_constraint("uq_transactions_user_source_external_id", "transactions", type_="unique")
    op.create_unique_constraint(
        "uq_transactions_source_external_id", "transactions", ["source", "external_id"]
    )

    op.drop_constraint("fk_attachments_user_id_users", "attachments", type_="foreignkey")
    op.drop_constraint("fk_transactions_user_id_users", "transactions", type_="foreignkey")
    op.drop_column("attachments", "user_id")
    op.drop_column("transactions", "user_id")

    op.drop_table("user_sessions")
    op.drop_table("users")
