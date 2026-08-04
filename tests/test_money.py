"""Cent-Rundung. Der Kern ist: kaufmännisch, nicht Banker's."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.money import format_cents, line_total_cents, round_half_up, to_cents


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("0.5", 1),
        ("1.5", 2),
        ("2.5", 3),  # Pythons round() liefert hier 2 — genau der Unterschied
        ("3.5", 4),
        ("-0.5", -1),
        ("-2.5", -3),
        ("2.4", 2),
        ("2.6", 3),
    ],
)
def test_round_half_up_ist_kaufmaennisch(value: str, expected: int) -> None:
    assert round_half_up(Decimal(value)) == expected


def test_round_half_up_weicht_von_builtin_round_ab() -> None:
    # Der Grund, warum es diese Funktion überhaupt gibt.
    assert round(2.5) == 2
    assert round_half_up(Decimal("2.5")) == 3


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("19.99", 1999),
        ("0.01", 1),
        ("0.005", 1),  # eine halbe Cent-Stelle rundet auf
        ("0.004", 0),
        ("-12.34", -1234),
        ("1000", 100_000),
    ],
)
def test_to_cents(value: str, expected: int) -> None:
    assert to_cents(Decimal(value)) == expected


def test_to_cents_lehnt_float_ab() -> None:
    # 19.99 ist als float nicht 19.99. Diese Ungenauigkeit soll gar nicht
    # erst ins System kommen.
    with pytest.raises(TypeError):
        to_cents(19.99)  # type: ignore[arg-type]


def test_to_cents_meldet_muell_als_wertfehler() -> None:
    with pytest.raises(ValueError):
        to_cents("keine Zahl")


@pytest.mark.parametrize(
    ("qty", "unit_price_cents", "expected"),
    [
        ("1", 1999, 1999),
        ("3", 150, 450),
        ("0.375", 599, 225),  # 224.625 -> 225
        ("2.5", 99, 248),  # 247.5 -> 248, nicht 247
        ("0.001", 1, 0),
    ],
)
def test_line_total_cents(qty: str, unit_price_cents: int, expected: int) -> None:
    assert line_total_cents(Decimal(qty), unit_price_cents) == expected


@pytest.mark.parametrize(
    ("cents", "expected"),
    [
        (1999, "19,99 EUR"),
        (-1999, "-19,99 EUR"),
        (5, "0,05 EUR"),
        (0, "0,00 EUR"),
        (123_456_789, "1.234.567,89 EUR"),
    ],
)
def test_format_cents(cents: int, expected: str) -> None:
    assert format_cents(cents) == expected
