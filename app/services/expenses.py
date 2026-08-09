"""Businesslogik für Buchungen. Router validieren, hier wird entschieden."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import utcnow
from app.models.line_item import LineItem
from app.models.transaction import SOURCE_MANUAL, Transaction
from app.money import line_total_cents
from app.schemas.expense import ExpenseCreate, LineItemIn

log = logging.getLogger(__name__)


def build_line_item(item: LineItemIn, position: int) -> LineItem:
    total = item.total_cents
    if total is None and item.qty is not None and item.unit_price_cents is not None:
        # Kaufmännisch runden, nicht Banker's — siehe app/money.py.
        total = line_total_cents(item.qty, item.unit_price_cents)

    return LineItem(
        name=item.name,
        category=item.category,
        qty=item.qty,
        unit_price_cents=item.unit_price_cents,
        total_cents=total,
        position=item.position if item.position is not None else position,
    )


async def find_by_external_id(
    session: AsyncSession, user_id: uuid.UUID, source: str, external_id: str
) -> Transaction | None:
    """Der Idempotenz-Treffer — immer **innerhalb** eines Benutzers.

    Ohne ``user_id`` bekäme die zweite Person im Haushalt die Buchung der
    ersten zurück, sobald beide denselben Bon fotografieren: der sha256 ist
    derselbe, und die Antwort wäre eine fremde Buchung.
    """
    result = await session.execute(
        select(Transaction).where(
            Transaction.user_id == user_id,
            Transaction.source == source,
            Transaction.external_id == external_id,
        )
    )
    return result.scalar_one_or_none()


async def create_expense(
    session: AsyncSession,
    payload: ExpenseCreate,
    user_id: uuid.UUID,
    idempotency_key: str | None = None,
) -> tuple[Transaction, bool]:
    """Legt eine Buchung an.

    Gibt ``(transaction, created)`` zurück. ``created=False`` heißt: unter
    diesem Idempotency-Key gab es die Buchung schon, es wurde nichts angelegt.
    """
    if idempotency_key:
        existing = await find_by_external_id(session, user_id, SOURCE_MANUAL, idempotency_key)
        if existing is not None:
            log.info(
                "Idempotency-Key %s bereits bekannt, gebe %s zurück",
                idempotency_key,
                existing.id,
            )
            return existing, False

    transaction = Transaction(
        user_id=user_id,
        booked_at=payload.booked_at or utcnow(),
        merchant=payload.merchant,
        amount_cents=payload.amount_cents,
        currency=payload.currency,
        category=payload.category,
        payment_method=payload.payment_method,
        note=payload.note,
        source=SOURCE_MANUAL,
        external_id=idempotency_key,
        line_items=[build_line_item(item, i) for i, item in enumerate(payload.line_items)],
    )
    session.add(transaction)

    try:
        await session.commit()
    except IntegrityError:
        # Zwei parallele Requests mit demselben Key: der erste hat gewonnen,
        # der Unique-Constraint hat den zweiten gestoppt. Kein Fehlerfall —
        # genau das soll Idempotenz leisten.
        await session.rollback()
        if not idempotency_key:
            raise
        existing = await find_by_external_id(session, user_id, SOURCE_MANUAL, idempotency_key)
        if existing is None:
            raise
        log.info("Wettlauf um Idempotency-Key %s, gebe %s zurück", idempotency_key, existing.id)
        return existing, False

    await session.refresh(transaction)
    return transaction, True


async def list_expenses(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    status: str | None = None,
    source: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Transaction], int]:
    """Gefilterte, paginierte Liste. Zweiter Rückgabewert ist die Gesamtzahl.

    ``user_id`` ist Pflicht und steht bewusst vor den Schlüsselwortargumenten:
    ein vergessener Eigentümerfilter ist hier kein Schönheitsfehler, sondern
    fremde Buchungen in der eigenen Liste.
    """
    filters = [Transaction.user_id == user_id]
    if status is not None:
        filters.append(Transaction.status == status)
    if source is not None:
        filters.append(Transaction.source == source)
    if date_from is not None:
        filters.append(Transaction.booked_at >= date_from)
    if date_to is not None:
        filters.append(Transaction.booked_at <= date_to)

    total = await session.scalar(
        select(func.count()).select_from(Transaction).where(*filters)
    )

    result = await session.execute(
        select(Transaction)
        .where(*filters)
        # id als zweites Kriterium: ohne stabilen Tiebreaker kann dieselbe
        # Zeile bei gleichem booked_at auf zwei Seiten auftauchen oder fehlen.
        .order_by(Transaction.booked_at.desc(), Transaction.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(result.scalars().all()), int(total or 0)


async def recent_expenses(
    session: AsyncSession, user_id: uuid.UUID, limit: int = 50
) -> list[Transaction]:
    items, _ = await list_expenses(session, user_id, limit=limit)
    return items


async def find_owned(
    session: AsyncSession, transaction_id: uuid.UUID, user_id: uuid.UUID
) -> Transaction | None:
    """Eine eigene Buchung, oder ``None``.

    Der Eigentümerfilter steht in der Abfrage, nicht in einem ``if`` danach.
    Ein nicht existierender und ein fremder Datensatz sind damit von außen
    dasselbe — eine 404 verrät nicht, dass es die ID woanders gibt.
    """
    return await session.scalar(
        select(Transaction).where(
            Transaction.id == transaction_id, Transaction.user_id == user_id
        )
    )
