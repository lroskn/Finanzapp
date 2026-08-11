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
* **Der Anteil wird auf die Elemente verteilt**, sobald welche da sind — auch
  wenn die ganze Buchung gemeint war. Was das soll, steht am Modell
  ``ExpenseShareItem``; kurz: sonst geht die Warengruppen-Aufschlüsselung der
  Auswertung nicht mehr auf die Segmentsumme auf.

Was ein Anteil für die **Zahlen beider Seiten** bedeutet, steht nicht hier,
sondern in ``app/services/ledger.py``: die Buchung bleibt unverändert beim
Ersteller, und wer sie in seiner Liste und seiner Auswertung mit welchem
Betrag sieht, rechnet der Ledger aus.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Select, case, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import i18n
from app.db.base import utcnow
from app.models.line_item import LineItem
from app.models.share import (
    MODE_EVEN,
    MODE_FULL,
    MODE_REVERSE,
    MODES,
    ExpenseShare,
    ExpenseShareItem,
)
from app.models.transaction import Transaction
from app.models.user import User
from app.money import round_half_up

log = logging.getLogger(__name__)


class ShareError(ValueError):
    """Fachlicher Fehler beim Teilen — wird vom Router zu 4xx.

    Trägt einen Katalogschlüssel statt eines fertigen Satzes: der Router kennt
    den angemeldeten Benutzer und damit dessen Sprache, dieser Service nicht.
    ``str(exc)`` bleibt trotzdem lesbar — es rendert die deutsche Fassung, und
    genau die will man im Log haben, unabhängig davon, wer gerade angemeldet
    war.
    """

    def __init__(self, key: str, **params: object) -> None:
        self.key = key
        self.params = params
        super().__init__(i18n.t(key, i18n.DEFAULT_LANGUAGE, **params))

    def localized(self, lang: str) -> str:
        return i18n.t(self.key, lang, **self.params)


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
        raise ShareError("error.share_mode_allowed", mode=repr(mode), allowed=sorted(MODES))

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


def distribute(total: int, weights: Sequence[int]) -> list[int]:
    """Verteilt ``total`` Cent auf Gewichte, ohne dass ein Cent verlorengeht.

    Größte-Reste-Verfahren: erst ganzzahlig anteilig, dann bekommen die
    Positionen mit dem größten Rest je einen Cent obendrauf. Die Summe der
    Rückgabe ist **exakt** ``total`` — das ist der ganze Zweck. Anteil und
    Aufschlüsselung dürfen nicht auseinanderlaufen, sonst zeigt die Auswertung
    eine andere Zahl als der Saldo.

    Gerechnet wird über den Betrag und das Vorzeichen getrennt: bei negativen
    Zahlen läuft Ganzzahldivision in Python Richtung minus unendlich, und der
    Rest wäre dann nicht mehr das, was hier verteilt werden soll.
    """
    if not weights:
        return []

    sign = -1 if total < 0 else 1
    magnitude = abs(total)
    base = sum(weights)
    if base <= 0:
        # Nur Nullgewichte. Anteilig gibt es da nichts, aber die Summe muss
        # stimmen — also alles auf die erste Zeile.
        return [total, *([0] * (len(weights) - 1))]

    floors = [magnitude * w // base for w in weights]
    rest = magnitude - sum(floors)
    # Der größte Rest zuerst; bei Gleichstand die vordere Position. Ohne den
    # Index als zweites Kriterium hinge die Verteilung an der Sortierstabilität.
    order = sorted(
        range(len(weights)),
        key=lambda i: (-((magnitude * weights[i]) % base), i),
    )
    for i in order[:rest]:
        floors[i] += 1
    return [sign * f for f in floors]


def shareable_items(transaction: Transaction) -> list[LineItem]:
    """Die Elemente, die sich einzeln teilen lassen.

    Ohne Betrag lässt sich nichts aufteilen, und eine Nullzeile beizulegen
    änderte am Anteil nichts — beides fliegt raus, damit die Auswahl in der
    Oberfläche nur Zeilen zeigt, bei denen ein Häkchen etwas bewirkt.
    """
    return [item for item in transaction.line_items if item.has_amount]


async def create_share(
    session: AsyncSession,
    transaction: Transaction,
    counterpart: User,
    mode: str = MODE_EVEN,
    amount_cents: int | None = None,
    note: str | None = None,
    line_item_ids: Sequence[uuid.UUID] | None = None,
) -> ExpenseShare:
    """Teilt eine Buchung — ganz oder einzelne Elemente — mit einer Person.

    ``transaction`` muss dem teilenden Benutzer gehören — geprüft wird das
    beim Laden (``expenses.find_owned``), nicht hier: eine fremde Buchung
    kommt gar nicht erst bis hierher.

    ``line_item_ids`` grenzt ein, **worauf** sich der Anteil bezieht. Ohne die
    Angabe ist die ganze Buchung gemeint; der Anteil wird trotzdem auf ihre
    Elemente verteilt, sofern es welche gibt (Begründung am Modell
    ``ExpenseShareItem``).
    """
    if counterpart.id == transaction.user_id:
        raise ShareError("error.share_self")
    if mode not in MODES:
        raise ShareError("error.share_mode", mode=repr(mode))

    available = shareable_items(transaction)

    if line_item_ids is None:
        chosen = available
        # Die ganze Buchung, also ihr Betrag — und nicht die Summe der
        # Elemente. Beides ist bei einem gebuchten Beleg dasselbe (die
        # Summenklammer erzwingt es), bei einer Handeingabe mit nur teilweise
        # erfassten Elementen aber nicht, und dort ist die Buchung gemeint.
        base = transaction.amount_cents
    else:
        # dict.fromkeys statt set: Duplikate raus, Reihenfolge bleibt — sie
        # entscheidet bei gleichem Rest, wer den zusätzlichen Cent bekommt.
        wanted = list(dict.fromkeys(line_item_ids))
        by_id = {item.id: item for item in available}
        if any(item_id not in by_id for item_id in wanted):
            # Fremd, unbekannt oder ohne Betrag sind von außen dasselbe. Die
            # IDs stehen bewusst nicht in der Meldung.
            raise ShareError("error.share_item_unknown")
        chosen = [by_id[item_id] for item_id in wanted]
        if not chosen:
            raise ShareError("error.share_no_items")
        base = sum(item.total_cents or 0 for item in chosen)

    cents = amount_cents if amount_cents is not None else amount_for_mode(mode, base)
    if cents == 0:
        raise ShareError("error.share_zero")

    share = ExpenseShare(
        transaction_id=transaction.id,
        owner_id=transaction.user_id,
        counterpart_id=counterpart.id,
        amount_cents=cents,
        mode=mode,
        note=note,
        items=[
            ExpenseShareItem(line_item_id=item.id, amount_cents=portion)
            for item, portion in zip(
                chosen,
                distribute(cents, [abs(item.total_cents or 0) for item in chosen]),
                strict=True,
            )
        ],
    )
    session.add(share)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise ShareError("error.share_duplicate") from None

    await session.refresh(share)
    log.info(
        "Buchung %s geteilt mit %s (%d Cent, %s, %d Elemente)",
        transaction.id,
        counterpart.public_id,
        cents,
        mode,
        len(share.items),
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


# ``shared_transaction_ids()`` stand hier einmal und markierte in der
# Buchungsliste, welche Zeilen geteilt sind. Ersetzt durch
# ``ledger.recent_rows()``: die Zeilen tragen ihre Anteile jetzt ohnehin mit,
# weil der Betrag daraus gerechnet wird. Ein zweiter SELECT für dieselbe
# Auskunft wäre nur eine weitere Stelle, die veralten kann.
