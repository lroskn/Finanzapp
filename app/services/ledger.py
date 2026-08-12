"""Was für mich zählt: eigene Buchungen minus abgegebene Anteile, plus übernommene.

Die Datenschicht kennt weiterhin nur **eine** Wahrheit pro Buchung: sie gehört
genau einer Person, trägt den Betrag, der auf dem Bon stand, und wird nie
umgeschrieben, weil jemand später etwas geteilt hat. Das ist die Festlegung aus
CLAUDE.md und sie bleibt.

Was sich geändert hat, ist die **Sicht** darauf. Wer 20 € auslegt und die
Hälfte teilt, hat 10 € ausgegeben, und die andere Person 10 € — und beide
wollen genau das in ihrer Liste und ihrer Auswertung sehen. Dieses Modul
rechnet diese Sicht aus, an einer einzigen Stelle:

* **Eine eigene Buchung zählt um die abgegebenen Anteile gekürzt.**
  ``amount_cents + Σ share.amount_cents`` — der Anteil steht vorzeichenbehaftet
  aus Sicht des Besitzers, eine Ausgabe negativ, eine Forderung positiv. Aus
  −20,00 € und +10,00 € werden also −10,00 €.
* **Ein übernommener Anteil zählt als eigene Zeile.** Betrag ist
  ``-share.amount_cents``, also die gedrehte Sicht des Gegenparts. Die Zeile
  ist eine *Ableitung*, keine zweite Buchung: es gibt keinen Datensatz, der
  zwei Leuten gehört, und eine zurückgenommene Teilung räumt sie ersatzlos weg.

Weil beide Seiten aus derselben Zahl entstehen, geht die Rechnung im Haushalt
auf: was der eine weniger zählt, zählt der andere mehr. Genau deshalb sitzt sie
hier und nicht je einmal in der Buchungsliste und in der Auswertung.

**Ausgeglichen heißt nicht weg.** Ein beglichener Posten fällt aus dem Saldo
(``shares.balances``), nicht aus dem Ledger: bezahlt zu haben ändert nichts
daran, dass die Ausgabe stattgefunden hat.

Zwei Ebenen, weil die Auswertung zwei braucht:

``transactions()`` liefert Buchungszeilen (Ring, Kennzahlen, Monatsbalken,
Saldokurve), ``items()`` die Elemente (Warengruppen im Detailfenster). Beide
sind ``UNION ALL``-Subqueries und stehen dort, wo sonst ``Transaction`` bzw.
``LineItem`` stünde.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import Subquery, func, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.line_item import LineItem
from app.models.share import ExpenseShare, ExpenseShareItem
from app.models.transaction import Transaction
from app.services import expenses as expense_service
from app.services.shares import shareable_items

# Herkunft einer Zeile in der Buchungsliste. Kein DB-Wert: ``source`` in der
# Tabelle sagt, woher die *Buchung* kam (manual, receipt), und das bleibt beim
# Ersteller. Diese Marke sagt, warum die Zeile bei *mir* steht.
KIND_OWN = "own"
KIND_INCOMING = "incoming"


# --------------------------------------------------------------------------- #
# SQL: die beiden Ledger-Sichten
# --------------------------------------------------------------------------- #


def _outgoing_adjustment(user_id: uuid.UUID):
    """Summe der Anteile, die von einer eigenen Buchung abgehen.

    Korreliert auf ``Transaction`` — steht also als Ausdruck *in* einem SELECT
    über die Buchungen und braucht kein GROUP BY um sich herum.
    """
    return (
        select(func.coalesce(func.sum(ExpenseShare.amount_cents), 0))
        .where(
            ExpenseShare.transaction_id == Transaction.id,
            ExpenseShare.owner_id == user_id,
        )
        .correlate(Transaction)
        .scalar_subquery()
    )


def _outgoing_item_adjustment(user_id: uuid.UUID):
    """Dasselbe eine Ebene tiefer: was von *diesem Element* abgegeben ist."""
    return (
        select(func.coalesce(func.sum(ExpenseShareItem.amount_cents), 0))
        .select_from(ExpenseShareItem)
        .join(ExpenseShare, ExpenseShare.id == ExpenseShareItem.share_id)
        .where(
            ExpenseShareItem.line_item_id == LineItem.id,
            ExpenseShare.owner_id == user_id,
        )
        .correlate(LineItem)
        .scalar_subquery()
    )


def transactions(user_id: uuid.UUID) -> Subquery:
    """Buchungszeilen aus Sicht eines Benutzers.

    Spalten: ``transaction_id``, ``booked_at``, ``merchant``, ``category``,
    ``currency``, ``amount_cents`` (bereits verrechnet).

    Der Eigentümerfilter steckt in **beiden** Zweigen. Das ist die
    Datentrennung: ein Zweig ohne ihn brächte fremde Buchungen in die eigene
    Auswertung, und die Zahl sähe dabei völlig plausibel aus.
    """
    own = select(
        Transaction.id.label("transaction_id"),
        Transaction.booked_at.label("booked_at"),
        Transaction.merchant.label("merchant"),
        Transaction.category.label("category"),
        Transaction.currency.label("currency"),
        (Transaction.amount_cents + _outgoing_adjustment(user_id)).label("amount_cents"),
    ).where(Transaction.user_id == user_id)

    incoming = (
        select(
            Transaction.id,
            Transaction.booked_at,
            Transaction.merchant,
            Transaction.category,
            Transaction.currency,
            -ExpenseShare.amount_cents,
        )
        .select_from(ExpenseShare)
        .join(Transaction, Transaction.id == ExpenseShare.transaction_id)
        .where(ExpenseShare.counterpart_id == user_id)
    )

    return union_all(own, incoming).subquery("ledger_transactions")


def items(user_id: uuid.UUID) -> Subquery:
    """Elementzeilen aus Sicht eines Benutzers.

    Spalten: ``transaction_id``, ``group_category`` (die Warengruppe),
    ``amount_cents``. Alles Weitere — Zeitraum, Währung, Kategorie der
    Buchung — steht in ``transactions()``, und dorthin wird über
    ``transaction_id`` verbunden. Ein Benutzer hat je Buchung höchstens **eine**
    Zeile dort (entweder sie gehört ihm, oder er hat einen Anteil daran — mit
    sich selbst teilt niemand), deshalb ist dieser Join eindeutig.

    ``coalesce`` auf ``total_cents``: ein Element ohne Betrag ist im Ring der
    Restposten „nicht zugeordnet", und dafür muss es hier als 0 mitlaufen statt
    als NULL zu verschwinden — sonst würde die Zeile beim Aufaddieren still
    übergangen und der Restposten stimmte nicht mehr.
    """
    own = (
        select(
            LineItem.transaction_id.label("transaction_id"),
            LineItem.category.label("group_category"),
            (
                func.coalesce(LineItem.total_cents, 0) + _outgoing_item_adjustment(user_id)
            ).label("amount_cents"),
        )
        .select_from(LineItem)
        .join(Transaction, Transaction.id == LineItem.transaction_id)
        .where(Transaction.user_id == user_id)
    )

    incoming = (
        select(
            LineItem.transaction_id,
            LineItem.category,
            -ExpenseShareItem.amount_cents,
        )
        .select_from(ExpenseShareItem)
        .join(ExpenseShare, ExpenseShare.id == ExpenseShareItem.share_id)
        .join(LineItem, LineItem.id == ExpenseShareItem.line_item_id)
        .where(ExpenseShare.counterpart_id == user_id)
    )

    return union_all(own, incoming).subquery("ledger_items")


# --------------------------------------------------------------------------- #
# Python: die Zeilen der Buchungsliste
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class LedgerItem:
    """Ein Element einer Zeile, schon aus Sicht des Betrachters gerechnet."""

    name: str | None
    category: str | None
    qty: Decimal | None
    unit_price_cents: int | None
    # Der volle Betrag der Position, so wie er gebucht wurde.
    gross_cents: int | None
    # Was davon auf mich entfällt. Bei einer ungeteilten eigenen Position ist
    # das dasselbe; die Oberfläche zeigt die zweite Zahl nur, wenn sie abweicht.
    mine_cents: int

    @property
    def is_split(self) -> bool:
        return self.gross_cents is not None and self.gross_cents != self.mine_cents


@dataclass(frozen=True, slots=True)
class LedgerRow:
    """Eine Zeile der Buchungsliste — eigene Buchung oder übernommener Anteil."""

    kind: str
    transaction: Transaction
    # Aus Sicht des Betrachters, Anteile schon verrechnet.
    amount_cents: int
    # Der volle Betrag der Buchung. Steht als Kontext daneben, sobald geteilt
    # wurde: „5,00 € von 20,00 €" beantwortet die Rückfrage sofort.
    gross_cents: int
    items: list[LedgerItem] = field(default_factory=list)
    # Bei eigenen Zeilen: was ich abgegeben habe. Bei übernommenen: leer.
    outgoing: list[ExpenseShare] = field(default_factory=list)
    # Bei übernommenen Zeilen: der Anteil, aus dem sie entsteht.
    incoming: ExpenseShare | None = None

    @property
    def id(self) -> str:
        """Stabiler Schlüssel fürs Markup. Dieselbe Buchung kann bei mir nicht
        zweimal stehen — entweder sie gehört mir, oder ich habe einen Anteil."""
        return str(self.incoming.id if self.incoming else self.transaction.id)

    @property
    def is_own(self) -> bool:
        return self.kind == KIND_OWN

    @property
    def is_split(self) -> bool:
        return self.amount_cents != self.gross_cents

    @property
    def counterparts(self) -> list[str]:
        """Mit wem diese Zeile zu tun hat, für die Marke in der Liste."""
        if self.incoming is not None:
            return [self.incoming.owner.label]
        return [share.counterpart.label for share in self.outgoing]

    @property
    def shareable(self) -> list[LineItem]:
        """Elemente, die sich einzeln teilen lassen.

        Nur bei eigenen Zeilen: einen übernommenen Anteil weiterzureichen wäre
        eine Kette von Schuldposten über eine Buchung, die einem gar nicht
        gehört — und der Zweite in der Kette hätte den Beleg nie gesehen.
        """
        if not self.is_own:
            return []
        return shareable_items(self.transaction)

    # Was sich an dieser Zeile ändern lässt. Steht hier, damit die Seite es
    # **serverseitig** rendern kann: die Sperren sind Aussagen über die Daten,
    # und eine zweite Fassung davon in JS wäre genau der Driftfall, gegen den
    # in dieser App schon das Wörterbuch und die Vorverarbeitung abgesichert
    # sind. Die Begründungen stehen an den Funktionen in ``expenses``.
    #
    # Ein übernommener Anteil ist grundsätzlich unveränderlich: die Zeile ist
    # eine Ableitung und existiert nirgends als Datensatz. Für sie gibt es
    # nichts zu sperren, weil es nichts zu ändern gibt.

    @property
    def edit_block(self) -> str | None:
        if not self.is_own:
            return None
        return expense_service.edit_block(self.transaction)

    @property
    def amount_block(self) -> str | None:
        if not self.is_own:
            return None
        return expense_service.amount_block(self.transaction)

    @property
    def delete_block(self) -> str | None:
        if not self.is_own:
            return None
        return expense_service.delete_block(self.transaction)


def _own_row(transaction: Transaction, user_id: uuid.UUID) -> LedgerRow:
    outgoing = [s for s in transaction.shares if s.owner_id == user_id]
    given_away = sum(s.amount_cents for s in outgoing)

    per_item: dict[uuid.UUID, int] = {}
    for share in outgoing:
        for entry in share.items:
            per_item[entry.line_item_id] = per_item.get(entry.line_item_id, 0) + entry.amount_cents

    return LedgerRow(
        kind=KIND_OWN,
        transaction=transaction,
        amount_cents=transaction.amount_cents + given_away,
        gross_cents=transaction.amount_cents,
        items=[
            LedgerItem(
                name=item.name,
                category=item.category,
                qty=item.qty,
                unit_price_cents=item.unit_price_cents,
                gross_cents=item.total_cents,
                mine_cents=(item.total_cents or 0) + per_item.get(item.id, 0),
            )
            for item in transaction.line_items
        ],
        outgoing=outgoing,
    )


def _incoming_row(share: ExpenseShare) -> LedgerRow:
    """Eine fremde Buchung, so weit sie mich angeht.

    Übernommen wird **nur**, was im Anteil steht. Hat der Besitzer drei von
    acht Elementen geteilt, stehen hier drei — die anderen fünf sind sein
    Einkauf und gehen mich nichts an. Dieselbe Zurückhaltung wie beim Belegbild,
    das der Gegenpart ohnehin nicht zu sehen bekommt.
    """
    return LedgerRow(
        kind=KIND_INCOMING,
        transaction=share.transaction,
        amount_cents=-share.amount_cents,
        gross_cents=share.transaction.amount_cents,
        items=[
            LedgerItem(
                name=entry.line_item.name,
                category=entry.line_item.category,
                qty=entry.line_item.qty,
                unit_price_cents=entry.line_item.unit_price_cents,
                gross_cents=entry.line_item.total_cents,
                mine_cents=-entry.amount_cents,
            )
            for entry in sorted(
                share.items, key=lambda e: (e.line_item.position is None, e.line_item.position or 0)
            )
        ],
        incoming=share,
    )


async def incoming_shares(
    session: AsyncSession, user_id: uuid.UUID, limit: int = 50
) -> list[ExpenseShare]:
    """Anteile, die mir jemand gegeben hat — beglichene eingeschlossen.

    Ausgeglichen heißt „bezahlt", nicht „hat nie stattgefunden". Fiele die Zeile
    beim Ausgleichen aus der Liste, verschwände die Ausgabe rückwirkend aus dem
    eigenen Monat, sobald man das Geld überweist.

    Sortiert wird über ``transactions.booked_at`` und nicht über das Anlegen des
    Anteils: die Zeile steht in einer Liste nach *Buchungsdatum*, und wer einen
    Einkauf vom letzten Monat heute teilt, soll ihn dort finden, wo er
    hingehört.
    """
    rows = await session.scalars(
        select(ExpenseShare)
        .join(Transaction, Transaction.id == ExpenseShare.transaction_id)
        .where(ExpenseShare.counterpart_id == user_id)
        .order_by(Transaction.booked_at.desc(), Transaction.id.desc())
        .limit(limit)
    )
    return list(rows)


async def recent_rows(
    session: AsyncSession, user_id: uuid.UUID, limit: int = 50
) -> list[LedgerRow]:
    """Die Buchungsliste: eigene Buchungen und übernommene Anteile, neueste zuerst.

    Zusammengeführt wird in Python und nicht in SQL. Zwei Gründe: die Liste ist
    auf ``limit`` Zeilen gedeckelt und damit klein, und die Zeilen brauchen
    ohnehin ihre Elemente und ihre Anteile als Objekte — ein UNION lieferte
    Spalten, aus denen dann doch wieder nachgeladen werden müsste. Die
    SQL-Fassung oben ist für die Auswertung da, wo nur summiert wird.
    """
    own = await expense_service.recent_expenses(session, user_id, limit=limit)
    rows = [_own_row(transaction, user_id) for transaction in own]
    # Beide Seiten holen ``limit`` Zeilen; nach dem Sortieren bleiben die
    # ``limit`` jüngsten übrig. Weniger zu holen ginge nicht — die neuesten
    # Zeilen könnten alle aus einem der beiden Töpfe kommen.
    rows += [
        _incoming_row(share) for share in await incoming_shares(session, user_id, limit=limit)
    ]

    rows.sort(key=lambda row: (row.transaction.booked_at, row.transaction.id), reverse=True)
    return rows[:limit]


__all__ = [
    "KIND_INCOMING",
    "KIND_OWN",
    "LedgerItem",
    "LedgerRow",
    "incoming_shares",
    "items",
    "recent_rows",
    "transactions",
]
