"""Aus einem geprüften Beleg wird eine Buchung.

Das ist der Schreibweg der Prüfseite. Er unterscheidet sich in zwei Punkten
von ``create_expense``, und deshalb steht er hier statt dort:

* ``source='receipt'`` und ``external_id = attachment.sha256``. Der Hash des
  Bildes ist der natürliche Idempotenz-Schlüssel — derselbe Beleg kann keine
  zweite Buchung erzeugen, auch wenn zweimal abgeschickt wird.
* Der Beleg wird verknüpft und sein ``ocr_status`` auf ``done`` gesetzt.
  ``done`` heißt in dieser App **"von einem Menschen geprüft und gebucht"**,
  nicht "OCR ist durchgelaufen". Nur deshalb darf die Retention Bilder mit
  diesem Status löschen, ohne dass dir beim Prüfen das Bild fehlt.
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import i18n
from app.db.base import utcnow
from app.models.attachment import OCR_DONE, Attachment
from app.models.transaction import SOURCE_RECEIPT, STATUS_CONFIRMED, Transaction
from app.schemas.receipt import ReceiptBookingCreate
from app.services.expenses import build_line_item

log = logging.getLogger(__name__)


class SumMismatch(ValueError):
    """Die Positionen summieren sich nicht auf den Belegbetrag.

    Trägt die Zahlen als Attribute und den Satz nur als abgeleitete Fassung:
    der Router kennt die Sprache des Aufrufers, dieser Service nicht.
    ``str(exc)`` bleibt deutsch — das ist die Fassung fürs Log.
    """

    KEY = "error.sum_mismatch"

    def __init__(self, expected: int, actual: int) -> None:
        self.expected = expected
        self.actual = actual
        super().__init__(self.localized(i18n.DEFAULT_LANGUAGE))

    def localized(self, lang: str) -> str:
        return i18n.t(
            self.KEY,
            lang,
            actual=self.actual,
            expected=self.expected,
            difference=self.actual - self.expected,
        )


async def find_by_attachment(session: AsyncSession, attachment: Attachment) -> Transaction | None:
    """Die Buchung zu einem Beleg, falls es sie schon gibt.

    Kein Eigentümerfilter nötig: der Beleg wurde bereits als eigener geladen
    (``receipts.find_by_id``), und seine Buchung gehört demselben Benutzer.
    """
    if attachment.transaction_id is None:
        return None
    return await session.scalar(
        select(Transaction).where(Transaction.id == attachment.transaction_id)
    )


async def book_receipt(
    session: AsyncSession,
    attachment: Attachment,
    payload: ReceiptBookingCreate,
) -> tuple[Transaction, bool]:
    """Legt die Buchung zu einem Beleg an.

    Gibt ``(transaction, created)`` zurück. ``created=False`` heißt: dieser
    Beleg war bereits gebucht, es wurde nichts angelegt und nichts geändert.

    Wirft ``SumMismatch``, wenn Positionen angegeben sind, die sich nicht auf
    ``amount_cents`` summieren. Das ist die eine Prüfung, die diese Daten
    überhaupt vertrauenswürdig macht: eine vergessene Zeile fällt hier auf und
    nicht Monate später in einer Auswertung. Wer nur den Gesamtbetrag erfassen
    will, gibt einfach keine Positionen an.
    """
    existing = await find_by_attachment(session, attachment)
    if existing is not None:
        log.info("Beleg %s ist bereits gebucht (%s)", attachment.id, existing.id)
        return existing, False

    line_items = [build_line_item(item, i) for i, item in enumerate(payload.line_items)]

    if line_items:
        # Nach dem Bauen summieren, nicht davor: total_cents kann aus
        # qty × unit_price_cents stammen und ist erst hier gefüllt.
        actual = sum(item.total_cents or 0 for item in line_items)
        if actual != payload.amount_cents:
            raise SumMismatch(expected=payload.amount_cents, actual=actual)

    transaction = Transaction(
        user_id=attachment.user_id,
        booked_at=payload.booked_at or utcnow(),
        merchant=payload.merchant,
        amount_cents=payload.amount_cents,
        currency=payload.currency,
        category=payload.category,
        payment_method=payload.payment_method,
        note=payload.note,
        source=SOURCE_RECEIPT,
        external_id=attachment.sha256,
        status=STATUS_CONFIRMED,
        line_items=line_items,
    )
    session.add(transaction)
    await session.flush()

    attachment.transaction_id = transaction.id
    # Ab hier darf die Retention das Bild wegräumen — es ist geprüft.
    attachment.ocr_status = OCR_DONE

    try:
        await session.commit()
    except IntegrityError:
        # UNIQUE (source, external_id) hat gegriffen: zwei parallele Requests
        # für denselben Beleg. Kein Fehlerfall, genau die gewollte Klammer.
        await session.rollback()
        duplicate = await session.scalar(
            select(Transaction).where(
                Transaction.user_id == attachment.user_id,
                Transaction.source == SOURCE_RECEIPT,
                Transaction.external_id == attachment.sha256,
            )
        )
        if duplicate is None:
            raise
        log.info("Wettlauf beim Buchen von Beleg %s, gebe %s zurück", attachment.id, duplicate.id)
        return duplicate, False

    await session.refresh(transaction)
    return transaction, True
