"""Geteilte Kosten: Anteile anlegen, Salden bilden, ausgleichen.

Das Modell steht in ``app/models/share.py``; hier ist die Logik. Drei
Eigenschaften sind der Kern und sollten beim Ändern nicht verlorengehen:

* **Der Betrag wird beim Teilen ausgerechnet und dann gespeichert.** Der Modus
  (50/50 usw.) ist nur die Rechenvorschrift für diesen einen Moment. Würde der
  Saldo jedes Mal neu aus der Buchung abgeleitet, änderte eine Korrektur an
  der Buchung rückwirkend eine Schuld, die vielleicht längst beglichen ist.
* **Der Gegenpart wird über seine Benutzer-ID benannt, nie ausgewählt.** Es
  gibt keinen Endpunkt, der Benutzer auflistet oder durchsucht. Wer teilen
  will, hat die ID vom Gegenüber bekommen.
* **Beide Seiten dürfen ausgleichen.** Wer bezahlt hat, weiß es zuerst; wer
  Geld bekommen hat, auch. Ein einseitiges Recht hieße, dass einer von beiden
  auf den anderen warten muss, um eine erledigte Zeile loszuwerden.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Select, case, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import utcnow
from app.models.share import MODE_EVEN, MODE_FULL, MODE_REVERSE, MODES, ExpenseShare
from app.models.transaction import Transaction
from app.models.user import User
from app.money import round_half_up

log = logging.getLogger(__name__)


class ShareError(ValueError):
    """Fachlicher Fehler beim Teilen — wird vom Router zu 4xx."""


def amount_for_mode(mode: str, transaction_amount_cents: int) -> int:
    """Der Schuldbetrag aus Modus und Buchungsbetrag.

    Buchungsbeträge sind negativ, wenn sie Ausgaben sind. Der Anteil ist
    vorzeichenbehaftet **aus Sicht des Besitzers**: positiv heißt, der andere
    schuldet ihm etwas. Für eine Ausgabe von −20,00 EUR ergibt 50/50 also
    +10,00 EUR — der andere zahlt dem Besitzer zehn Euro zurück.

    Bei einer Einnahme (positiver Betrag) dreht sich das mit: wer eine
    Erstattung für zwei kassiert hat, schuldet die Hälfte weiter.
    """
    if mode not in MODES:
        raise ShareError(f"Unbekannter Modus {mode!r}, erlaubt sind {sorted(MODES)}")

    magnitude = -transaction_amount_cents  # Ausgabe → positiv

    if mode == MODE_EVEN:
        # Kaufmännisch runden wie überall; bei ungeraden Cent trägt der
        # Besitzer den halben Cent mehr. Das ist willkürlich, aber es muss
        # jemand tun, und der Besitzer hat ausgelegt.
        return round_half_up(Decimal(magnitude) / 2)
    if mode == MODE_FULL:
        return magnitude
    # MODE_REVERSE: der Besitzer schuldet dem Gegenpart den ganzen Betrag.
    return -magnitude


async def create_share(
    session: AsyncSession,
    transaction: Transaction,
    counterpart: User,
    mode: str = MODE_EVEN,
    amount_cents: int | None = None,
    note: str | None = None,
) -> ExpenseShare:
    """Teilt eine Buchung mit einer Person.

    ``transaction`` muss dem teilenden Benutzer gehören — geprüft wird das
    beim Laden (``expenses.find_owned``), nicht hier: eine fremde Buchung
    kommt gar nicht erst bis hierher.
    """
    if counterpart.id == transaction.user_id:
        raise ShareError("Mit sich selbst teilen geht nicht")

    cents = amount_cents if amount_cents is not None else amount_for_mode(mode, transaction.amount_cents)
    if cents == 0:
        raise ShareError("Ein Anteil über 0 Cent ist keine Abmachung")
    if mode not in MODES:
        raise ShareError(f"Unbekannter Modus {mode!r}")

    share = ExpenseShare(
        transaction_id=transaction.id,
        owner_id=transaction.user_id,
        counterpart_id=counterpart.id,
        amount_cents=cents,
        mode=mode,
        note=note,
    )
    session.add(share)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise ShareError(
            "Diese Buchung ist mit dieser Person bereits geteilt"
        ) from None

    await session.refresh(share)
    log.info(
        "Buchung %s geteilt mit %s (%d Cent, %s)",
        transaction.id,
        counterpart.public_id,
        cents,
        mode,
    )
    return share


def _involving(user_id: uuid.UUID) -> Select[tuple[ExpenseShare]]:
    """Alle Anteile, an denen jemand beteiligt ist — als Besitzer oder Gegenpart."""
    return select(ExpenseShare).where(
        or_(ExpenseShare.owner_id == user_id, ExpenseShare.counterpart_id == user_id)
    )


async def find_for_user(
    session: AsyncSession, share_id: uuid.UUID, user_id: uuid.UUID
) -> ExpenseShare | None:
    return await session.scalar(_involving(user_id).where(ExpenseShare.id == share_id))


async def list_for_user(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    settled: bool | None = False,
    counterpart_id: uuid.UUID | None = None,
    limit: int = 100,
) -> list[ExpenseShare]:
    """Anteile aus Sicht eines Benutzers, neueste zuerst.

    ``settled=False`` (Default) zeigt nur Offenes — das ist die Frage, die
    diese Liste beantwortet. ``None`` zeigt alles.
    """
    stmt = _involving(user_id)
    if settled is True:
        stmt = stmt.where(ExpenseShare.settled_at.is_not(None))
    elif settled is False:
        stmt = stmt.where(ExpenseShare.settled_at.is_(None))
    if counterpart_id is not None:
        stmt = stmt.where(
            or_(
                ExpenseShare.owner_id == counterpart_id,
                ExpenseShare.counterpart_id == counterpart_id,
            )
        )

    result = await session.scalars(
        stmt.order_by(ExpenseShare.created_at.desc(), ExpenseShare.id.desc()).limit(limit)
    )
    return list(result)


@dataclass(frozen=True, slots=True)
class Balance:
    """Saldo gegenüber einer Person. ``net_cents`` positiv = die Person schuldet mir."""

    counterpart: User
    net_cents: int
    currency: str
    open_count: int
    last_shared_at: datetime


async def balances(session: AsyncSession, user_id: uuid.UUID) -> list[Balance]:
    """Offene Salden je Gegenpart, größter Betrag zuerst.

    Gerechnet wird in **einer** Abfrage über beide Richtungen: Anteile, bei
    denen ich Besitzer bin, zählen mit ihrem Vorzeichen; Anteile, bei denen
    ich der Gegenpart bin, mit umgekehrtem. Das ist dieselbe Drehung wie in
    ``ExpenseShare.signed_for``, hier nur in SQL, damit die Salden nicht in
    Python über alle Zeilen laufen müssen.

    Die Währung kommt aus der zugehörigen Buchung. Gemischte Währungen werden
    **nicht** addiert — jede Währung bekommt eine eigene Zeile, aus demselben
    Grund wie auf der Auswertungsseite.
    """
    other_id = case(
        (ExpenseShare.owner_id == user_id, ExpenseShare.counterpart_id),
        else_=ExpenseShare.owner_id,
    ).label("other_id")
    signed = func.sum(
        case(
            (ExpenseShare.owner_id == user_id, ExpenseShare.amount_cents),
            else_=-ExpenseShare.amount_cents,
        )
    ).label("net")

    rows = (
        await session.execute(
            select(
                other_id,
                Transaction.currency,
                signed,
                func.count().label("n"),
                func.max(ExpenseShare.created_at).label("last"),
            )
            .join(Transaction, Transaction.id == ExpenseShare.transaction_id)
            .where(
                or_(ExpenseShare.owner_id == user_id, ExpenseShare.counterpart_id == user_id),
                ExpenseShare.settled_at.is_(None),
            )
            .group_by(other_id, Transaction.currency)
        )
    ).all()

    if not rows:
        return []

    users = {
        u.id: u
        for u in await session.scalars(
            select(User).where(User.id.in_([r[0] for r in rows]))
        )
    }

    result = [
        Balance(
            counterpart=users[r[0]],
            net_cents=int(r[2] or 0),
            currency=r[1],
            open_count=int(r[3]),
            last_shared_at=r[4],
        )
        for r in rows
        if r[0] in users
    ]
    # Betragsmäßig größter Posten zuerst; bei Gleichstand der jüngste.
    return sorted(result, key=lambda b: (-abs(b.net_cents), -b.last_shared_at.timestamp()))


async def recent_counterparts(
    session: AsyncSession, user_id: uuid.UUID, limit: int = 8
) -> list[User]:
    """Mit wem zuletzt geteilt wurde — die „Zuletzt"-Liste im Teilen-Dialog.

    Das ist der einzige Weg, auf dem in dieser App eine Liste von Benutzern
    entsteht, und er ist selbstbeschränkend: es stehen ausschließlich Personen
    darin, mit denen bereits einmal bewusst geteilt wurde. Eine Aufstellung
    aller Konten auf dem Host gibt es nirgends.
    """
    other_id = case(
        (ExpenseShare.owner_id == user_id, ExpenseShare.counterpart_id),
        else_=ExpenseShare.owner_id,
    ).label("other_id")

    rows = (
        await session.execute(
            select(other_id, func.max(ExpenseShare.created_at).label("last"))
            .where(
                or_(ExpenseShare.owner_id == user_id, ExpenseShare.counterpart_id == user_id)
            )
            .group_by(other_id)
            .order_by(func.max(ExpenseShare.created_at).desc())
            .limit(limit)
        )
    ).all()

    if not rows:
        return []

    order = {r[0]: i for i, r in enumerate(rows)}
    users = await session.scalars(select(User).where(User.id.in_(list(order))))
    return sorted(users, key=lambda u: order[u.id])


async def settle(
    session: AsyncSession, share: ExpenseShare, by_user: User, settled: bool = True
) -> ExpenseShare:
    """Markiert einen Anteil als beglichen — oder nimmt das zurück.

    Zurücknehmen ist erlaubt, weil ein Fehlklick sonst nur noch über die
    Datenbank zu beheben wäre.
    """
    share.settled_at = utcnow() if settled else None
    share.settled_by_id = by_user.id if settled else None
    await session.commit()
    await session.refresh(share)
    return share


async def delete_share(session: AsyncSession, share: ExpenseShare) -> None:
    """Nimmt eine Teilung ganz zurück. Nur der Besitzer der Buchung darf das —
    geprüft wird im Router."""
    await session.delete(share)
    await session.commit()


async def shared_transaction_ids(
    session: AsyncSession, user_id: uuid.UUID
) -> set[uuid.UUID]:
    """IDs eigener Buchungen, die geteilt sind — für die Markierung in der Liste."""
    rows = await session.scalars(
        select(ExpenseShare.transaction_id).where(ExpenseShare.owner_id == user_id)
    )
    return set(rows)
