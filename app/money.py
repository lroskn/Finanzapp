"""Geldrechnen. Cent-Integer, kaufmännische Rundung.

Pythons eingebautes ``round()`` rundet nach Banker's Rounding (round-half-even):
``round(0.5)`` ist 0, ``round(2.5)`` ist 2. Für Geldbeträge ist das falsch —
Rechnungen und Kassenbons runden kaufmännisch auf. Deshalb hier explizit
``ROUND_HALF_UP``.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CENTS_PER_UNIT = Decimal(100)


def round_half_up(value: Decimal) -> int:
    """Rundet auf eine ganze Zahl, kaufmännisch (0.5 → 1, -0.5 → -1)."""
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def to_cents(value: Decimal | int | str) -> int:
    """Wandelt einen Betrag in Währungseinheiten (z. B. Euro) in Cent.

    Nimmt bewusst kein ``float`` entgegen — 19.99 ist als float nicht 19.99,
    und genau diese Ungenauigkeit soll gar nicht erst ins System kommen.
    """
    if isinstance(value, float):  # pragma: no cover - defensiv, siehe Docstring
        raise TypeError("float ist für Geldbeträge nicht zulässig, Decimal oder str verwenden")
    try:
        amount = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"{value!r} ist kein gültiger Betrag") from exc
    return round_half_up(amount * CENTS_PER_UNIT)


def line_total_cents(qty: Decimal, unit_price_cents: int) -> int:
    """Positionssumme aus Menge und Stückpreis, kaufmännisch gerundet.

    Menge darf Bruchteile haben (0.375 kg), das Ergebnis ist immer ganzzahlig.
    """
    return round_half_up(Decimal(qty) * Decimal(unit_price_cents))


def format_cents(cents: int, currency: str = "EUR") -> str:
    """Nur für die Anzeige im Template — deutsche Schreibweise."""
    sign = "-" if cents < 0 else ""
    whole, part = divmod(abs(cents), 100)
    return f"{sign}{whole:,}".replace(",", ".") + f",{part:02d} {currency}"


def format_qty(qty: Decimal | None, empty: str = "—") -> str:
    """Menge fürs Template — deutsche Schreibweise, ohne Nachkommanullen.

    ``NUMERIC(10,3)`` liefert ``2.000`` auch dort, wo jemand schlicht „2" meinte;
    das als „2,000" anzuzeigen liest sich wie eine abgewogene Menge.
    ``normalize()`` wirft die Nullen weg, ``format(…, "f")`` verhindert, dass
    daraus bei glatten Tausendern eine Exponentialschreibweise wird.
    """
    if qty is None:
        return empty
    return format(qty.normalize(), "f").replace(".", ",")


def format_percent(share: Decimal) -> str:
    """Prozentanteil fürs Template — deutsche Schreibweise, eine Nachkommastelle.

    Gerundet wird hier bewusst **nicht**: die Anteile kommen fertig aus
    ``app/services/reporting.py``, wo der letzte die Rundungsdifferenz trägt,
    damit sich eine Spalte auf exakt 100,0 % summiert. Ein zweites Runden an
    dieser Stelle könnte genau das wieder kaputt machen.
    """
    return f"{share:.1f}".replace(".", ",") + " %"
