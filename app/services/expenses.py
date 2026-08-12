"""Businesslogik für Buchungen. Router validieren, hier wird entschieden.

Seit August 2026 lässt sich eine Buchung auch **ändern und löschen**. Das
widerspricht dem „abgeschlossenen Datensatz" aus CLAUDE.md nicht: was dort
geschützt wird, ist die Änderung als *Nebenwirkung* — ein korrigierter
Wörterbucheintrag darf keine Buchung umschreiben, eine spätere Abmachung
keinen Betrag. Ein Mensch, der seinen eigenen Tippfehler korrigiert, ist die
bewusste Aktion, die dort ausdrücklich offengelassen ist.

Getragen wird das von den Bremsen unter „Was geändert werden darf". Sie sind
nicht Beiwerk, sondern der Grund, warum der Änderungsweg tragbar ist — wer sie
wegoptimiert, hat seine Begründung entfernt. Dieselbe Bauart wie bei
``subscriptions.plan_end``: erst eine Auskunft, was passieren würde, dann die
Tat.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import i18n
from app.db.base import utcnow
from app.models.attachment import OCR_NEEDS_REVIEW
from app.models.line_item import LineItem
from app.models.transaction import SOURCE_MANUAL, SOURCE_SUBSCRIPTION, Transaction
from app.money import line_total_cents
from app.schemas.expense import ExpenseCreate, ExpenseUpdate, LineItemIn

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


# --------------------------------------------------------------------------
# Was geändert werden darf
# --------------------------------------------------------------------------

# Warum an einer Buchung etwas nicht geht. Wie bei ``subscriptions`` sind das
# Textmarken und keine Sätze: der Router übersetzt sie, die Oberfläche
# entscheidet daran, welches Feld sie sperrt.
BLOCK_SETTLED_SHARE = "settled_share"
BLOCK_OPEN_SHARE = "open_share"
BLOCK_LINE_ITEMS = "line_items"
BLOCK_SUBSCRIPTION = "subscription"

# Was eine Korrektur anfassen darf, ohne dass sonst etwas nachgezogen werden
# muss. Alles hier ist reine Beschriftung der Buchung — kein Betrag, keine
# Herkunft, kein Eigentümer.
EDITABLE_FIELDS = ("booked_at", "merchant", "category", "payment_method", "note")

# Der Betrag steht daneben, weil er eigene Bremsen hat.
AMOUNT_FIELDS = ("amount_cents", "currency")

BLOCK_MESSAGES: dict[str, str] = {
    BLOCK_SETTLED_SHARE: "error.edit_settled_share",
    BLOCK_OPEN_SHARE: "error.edit_amount_open_share",
    BLOCK_LINE_ITEMS: "error.edit_amount_line_items",
    BLOCK_SUBSCRIPTION: "error.delete_subscription",
}


class EditError(ValueError):
    """Fachlicher Fehler beim Ändern oder Löschen — wird vom Router zu 409.

    Trägt einen Katalogschlüssel statt eines fertigen Satzes, aus demselben
    Grund wie ``ShareError``: der Service kennt die Sprache des Aufrufers
    nicht, und ``str(exc)`` soll fürs Log deutsch bleiben.
    """

    def __init__(self, key: str, **params: object) -> None:
        self.key = key
        self.params = params
        super().__init__(i18n.t(key, i18n.DEFAULT_LANGUAGE, **params))

    def localized(self, lang: str) -> str:
        return i18n.t(self.key, lang, **self.params)


def _has_settled_share(transaction: Transaction) -> bool:
    return any(share.is_settled for share in transaction.shares)


def edit_block(transaction: Transaction) -> str | None:
    """Warum an dieser Buchung **gar nichts** geändert werden darf.

    Nur ein ausgeglichener Anteil sperrt vollständig: dort ist echtes Geld
    geflossen, und ab da ist die Zeile nicht mehr bloß die eigene Notiz über
    einen Einkauf. Dieselbe Grenze zieht ``subscriptions._block_reason``.
    """
    if _has_settled_share(transaction):
        return BLOCK_SETTLED_SHARE
    return None


def amount_block(transaction: Transaction) -> str | None:
    """Warum Betrag und Währung feststehen — oder ``None``.

    Drei Gründe, und alle drei sind Zusagen, die anderswo schon eingelöst
    wurden:

    * **Ein ausgeglichener Anteil.** Siehe ``edit_block``.
    * **Ein offener Anteil.** ``expense_shares.amount_cents`` wird bewusst
      gespeichert und nicht aus der Buchung abgeleitet, damit eine Korrektur
      keine Schuld rückwirkend verändert (CLAUDE.md, „Der Betrag wird
      gespeichert, nicht die Regel"). Genau deshalb darf der Betrag hier nicht
      wandern: die Zahl im Saldo bliebe stehen, die daneben änderte sich, und
      niemand sähe der Zeile an, welche von beiden gemeint ist. Wer korrigieren
      muss, nimmt die Teilung zurück und teilt neu.
    * **Elemente.** Es gibt keinen Änderungsweg für ``line_items`` — die
      Summenklammer ``sum(line_items) == amount_cents`` bliebe sonst mit jeder
      Betragskorrektur zurück. Eine Buchung mit Elementen ist ein geprüfter
      Beleg; ihn umzuschreiben ist Sache der Prüfseite, nicht eines
      Korrekturfelds.
    """
    if _has_settled_share(transaction):
        return BLOCK_SETTLED_SHARE
    if transaction.shares:
        return BLOCK_OPEN_SHARE
    if transaction.line_items:
        return BLOCK_LINE_ITEMS
    return None


def delete_block(transaction: Transaction) -> str | None:
    """Warum diese Buchung nicht gelöscht werden darf — oder ``None``.

    Der zweite Grund ist der unauffälligere: eine Abo-Buchung zu löschen ist
    **wirkungslos**. Offene Fälligkeiten sind die Differenz aus ``due_dates()``
    und den vorhandenen ``external_id``-Werten (CLAUDE.md, „Fälligkeiten stehen
    nirgends") — eine gelöschte Zeile ist damit wieder offen und wird beim
    nächsten Seitenaufruf neu gebucht. Der Weg, sie loszuwerden, ist ``ends_on``
    am Abo, und nur der räumt auch die Regel dahinter weg.
    """
    if _has_settled_share(transaction):
        return BLOCK_SETTLED_SHARE
    if transaction.source == SOURCE_SUBSCRIPTION:
        return BLOCK_SUBSCRIPTION
    return None


async def update_expense(
    session: AsyncSession, transaction: Transaction, payload: ExpenseUpdate
) -> Transaction:
    """Ändert die gesetzten Felder einer Buchung — und nur die.

    Was **nie** mitgeht, ist der Rahmen: ``user_id``, ``source``,
    ``external_id``, ``status`` und die Elemente. Der Eigentümer ist dabei der
    wichtigste: ``expense_shares.owner_id`` spiegelt ihn, und die Salden laufen
    über diese Spalte statt über einen Join. Ein Änderungsweg, der den
    Eigentümer verschiebt, ließe beide auseinanderlaufen. Deshalb steht er
    nicht im Schema und wird hier auch nicht gelesen.

    ``model_fields_set`` unterscheidet „nicht mitgeschickt" von „ausdrücklich
    auf null gesetzt": Kategorie und Notiz *sollen* sich leeren lassen, und ein
    Vergleich gegen ``None`` könnte das nicht.
    """
    sent = payload.model_fields_set

    blocked = edit_block(transaction)
    if blocked is not None:
        raise EditError(BLOCK_MESSAGES[blocked])

    if sent & set(AMOUNT_FIELDS):
        blocked = amount_block(transaction)
        if blocked is not None:
            raise EditError(BLOCK_MESSAGES[blocked])

    for name in (*EDITABLE_FIELDS, *AMOUNT_FIELDS):
        if name in sent:
            setattr(transaction, name, getattr(payload, name))

    await session.commit()
    await session.refresh(transaction)
    log.info("Buchung %s geändert: %s", transaction.id, sorted(sent))
    return transaction


@dataclass(frozen=True)
class DeletePlan:
    """Was das Löschen anrichten würde.

    Hält bewusst **Zahlen und Namen statt ORM-Objekten**: dieselbe Instanz
    beschreibt die Vorschau *und* das Ergebnis, und nach dem ``session.delete``
    wäre jeder Zugriff auf ein gelöschtes Objekt ein Fehler.
    """

    blocked: str | None = None
    amount_cents: int = 0
    currency: str = "EUR"
    merchant: str | None = None
    # Elemente verschwinden per ``delete-orphan`` mit; sie sind Teil der
    # Buchung und existieren ohne sie nicht.
    item_count: int = 0
    # Gegenparts, deren übernommene Zeile ersatzlos verschwindet. Genau das
    # passiert schon heute beim Zurücknehmen einer Teilung — die Zeile drüben
    # ist eine Ableitung, kein zweiter Datensatz.
    share_labels: list[str] = field(default_factory=list)
    # Belege gehen **nicht** mit: ``ocr_raw`` und ``sha256`` sind dauerhaft.
    # Sie kehren als ungebucht nach /pruefen zurück.
    receipt_count: int = 0
    # Davon die, deren Bild noch auf der Platte liegt. Bei den übrigen hat die
    # Retention es längst geräumt, und die Prüfseite zeigt sie ohne Bild.
    receipt_images: int = 0

    @property
    def is_blocked(self) -> bool:
        return self.blocked is not None


def plan_delete(transaction: Transaction) -> DeletePlan:
    """Was ein Löschen entfernen würde — ohne etwas zu tun.

    Braucht keine Abfrage: Elemente, Anteile und Belege hängen per ``selectin``
    ohnehin an der Buchung.
    """
    return DeletePlan(
        blocked=delete_block(transaction),
        amount_cents=transaction.amount_cents,
        currency=transaction.currency,
        merchant=transaction.merchant,
        item_count=len(transaction.line_items),
        share_labels=[share.counterpart.label for share in transaction.shares],
        receipt_count=len(transaction.attachments),
        receipt_images=sum(1 for a in transaction.attachments if a.file_path),
    )


async def delete_expense(session: AsyncSession, transaction: Transaction) -> DeletePlan:
    """Löscht eine Buchung samt Elementen und Anteilen.

    Der Beleg bleibt und kommt nach ``/pruefen`` zurück
    (``attachments.transaction_id`` ist ``ON DELETE SET NULL``). Sein Status
    geht dabei auf ``needs_review`` zurück, und zwar aus zwei Gründen: er
    landet damit in der Sortierung der Prüfseite wieder oben, und die Retention
    fasst ihn nicht mehr an — löschbar ist dort ausschließlich ``done``, und
    ``done`` heißt „von einem Menschen geprüft und gebucht". Ohne diesen
    Rückschritt wäre der Beleg ungebucht und trotzdem zum Wegräumen
    freigegeben, also womöglich weg, bevor jemand ihn erneut prüfen kann.
    """
    plan = plan_delete(transaction)
    if plan.is_blocked:
        raise EditError(BLOCK_MESSAGES[plan.blocked])

    for attachment in transaction.attachments:
        attachment.ocr_status = OCR_NEEDS_REVIEW

    await session.delete(transaction)
    await session.commit()
    log.info(
        "Buchung %s gelöscht — %d Elemente, %d Anteile, %d Belege zurück nach /pruefen",
        transaction.id,
        plan.item_count,
        len(plan.share_labels),
        plan.receipt_count,
    )
    return plan


__all__ = [
    "AMOUNT_FIELDS",
    "BLOCK_LINE_ITEMS",
    "BLOCK_OPEN_SHARE",
    "BLOCK_SETTLED_SHARE",
    "BLOCK_SUBSCRIPTION",
    "EDITABLE_FIELDS",
    "DeletePlan",
    "EditError",
    "amount_block",
    "build_line_item",
    "create_expense",
    "delete_block",
    "delete_expense",
    "edit_block",
    "find_by_external_id",
    "find_owned",
    "list_expenses",
    "plan_delete",
    "recent_expenses",
    "update_expense",
]
