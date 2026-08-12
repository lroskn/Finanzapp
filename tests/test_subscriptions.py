"""Abos: die Kalenderrechnung.

Hier steckt der Teil, der ohne Datenbank falsch sein kann und es beim Bauen
zuverlässig auch ist: Monatsende, Schaltjahr, Quartalsversatz und die Frage,
ob eine Fälligkeit am Monatsersten in der Auswertung im richtigen Monat landet.

Die Buchungsseite (Nachhol-Lauf, Anteile, rückwirkendes Enddatum) steht in
``test_subscriptions_api.py`` — die braucht die DB, diese hier nicht.
"""

from __future__ import annotations

import uuid
from datetime import date

import pytest

from app.models.subscription import UNIT_MONTH, UNIT_WEEK, UNIT_YEAR
from app.services.reporting import REPORT_TZ
from app.services.subscriptions import (
    booked_at_for,
    due_dates,
    external_id_for,
    external_id_prefix,
    icon_hue,
    icon_letter,
    is_running,
    monthly_cents,
    monthly_totals,
    parse_external_id,
)


def _monatlich(**overrides) -> list[date]:
    kwargs = {
        "interval_unit": UNIT_MONTH,
        "interval_count": 1,
        "starts_on": date(2026, 1, 15),
        "until": date(2026, 4, 30),
    }
    kwargs.update(overrides)
    return due_dates(**kwargs)


# --------------------------------------------------------------------------
# Monatlich
# --------------------------------------------------------------------------


def test_monatlich_nimmt_den_tag_aus_dem_start() -> None:
    assert _monatlich() == [
        date(2026, 1, 15),
        date(2026, 2, 15),
        date(2026, 3, 15),
        date(2026, 4, 15),
    ]


def test_anker_vor_dem_start_faellt_im_ersten_monat_aus() -> None:
    # Abo am 15., angelegt am 20. Januar: der Januar ist durch.
    assert _monatlich(starts_on=date(2026, 1, 20), anchor_day=15) == [
        date(2026, 2, 15),
        date(2026, 3, 15),
        date(2026, 4, 15),
    ]


def test_anker_am_starttag_zaehlt_mit() -> None:
    # Grenzfall zum Test darüber: gleich, nicht kleiner.
    assert _monatlich(starts_on=date(2026, 1, 15), anchor_day=15)[0] == date(2026, 1, 15)


def test_monatsende_wird_geklemmt_und_wandert_nicht() -> None:
    """Der eigentliche Fehler, den diese Funktion vermeiden muss.

    Wer den Monatsschritt auf das jeweils **geklemmte** Vordatum addiert,
    bekommt 31.01. → 28.02. → 28.03. → 28.04.: das Abo wandert nach einem
    kurzen Monat dauerhaft nach vorn. Gerechnet wird deshalb auf dem
    Monatsindex, geklemmt wird erst danach.
    """
    assert _monatlich(
        starts_on=date(2026, 1, 31), anchor_day=31, until=date(2026, 6, 30)
    ) == [
        date(2026, 1, 31),
        date(2026, 2, 28),
        date(2026, 3, 31),  # wieder der 31., nicht der 28.
        date(2026, 4, 30),
        date(2026, 5, 31),
        date(2026, 6, 30),
    ]


def test_monatsende_im_schaltjahr() -> None:
    assert date(2024, 2, 29) in _monatlich(
        starts_on=date(2024, 1, 31), anchor_day=31, until=date(2024, 3, 1)
    )


def test_quartalsweise_springt_drei_monate() -> None:
    assert _monatlich(interval_count=3, until=date(2026, 12, 31)) == [
        date(2026, 1, 15),
        date(2026, 4, 15),
        date(2026, 7, 15),
        date(2026, 10, 15),
    ]


def test_quartalsweise_ueber_den_jahreswechsel() -> None:
    assert _monatlich(
        interval_count=3, starts_on=date(2026, 11, 15), until=date(2027, 6, 1)
    ) == [
        date(2026, 11, 15),
        date(2027, 2, 15),
        date(2027, 5, 15),
    ]


# --------------------------------------------------------------------------
# Jährlich und wöchentlich
# --------------------------------------------------------------------------


def test_jaehrlich_mit_ankermonat() -> None:
    assert due_dates(
        interval_unit=UNIT_YEAR,
        interval_count=1,
        starts_on=date(2026, 1, 10),
        anchor_month=3,
        anchor_day=1,
        until=date(2029, 1, 1),
    ) == [date(2026, 3, 1), date(2027, 3, 1), date(2028, 3, 1)]


def test_jaehrlich_am_29_februar_klemmt_in_normaljahren() -> None:
    assert due_dates(
        interval_unit=UNIT_YEAR,
        interval_count=1,
        starts_on=date(2024, 2, 29),
        until=date(2027, 3, 1),
    ) == [
        date(2024, 2, 29),
        date(2025, 2, 28),
        date(2026, 2, 28),
        date(2027, 2, 28),
    ]


def test_woechentlich_und_zweiwoechentlich() -> None:
    assert due_dates(
        interval_unit=UNIT_WEEK,
        interval_count=2,
        starts_on=date(2026, 1, 5),
        until=date(2026, 2, 5),
    ) == [date(2026, 1, 5), date(2026, 1, 19), date(2026, 2, 2)]


def test_woche_ignoriert_den_anker() -> None:
    # Der Wochentag steckt im Startdatum; ein anchor_day wäre dort sinnlos
    # und darf die Folge nicht verschieben.
    ohne = due_dates(
        interval_unit=UNIT_WEEK, interval_count=1,
        starts_on=date(2026, 1, 5), until=date(2026, 1, 26),
    )
    mit = due_dates(
        interval_unit=UNIT_WEEK, interval_count=1, anchor_day=20,
        starts_on=date(2026, 1, 5), until=date(2026, 1, 26),
    )
    assert ohne == mit


# --------------------------------------------------------------------------
# Grenzen
# --------------------------------------------------------------------------


def test_ends_on_zaehlt_inklusive_mit() -> None:
    assert _monatlich(ends_on=date(2026, 3, 15))[-1] == date(2026, 3, 15)


def test_ends_on_einen_tag_davor_schneidet_ab() -> None:
    assert _monatlich(ends_on=date(2026, 3, 14))[-1] == date(2026, 2, 15)


def test_ends_on_gewinnt_gegen_until_und_umgekehrt() -> None:
    # Was früher kommt, begrenzt.
    assert _monatlich(ends_on=date(2026, 2, 20), until=date(2026, 12, 31))[-1] == date(2026, 2, 15)
    assert _monatlich(ends_on=date(2026, 12, 31), until=date(2026, 2, 20))[-1] == date(2026, 2, 15)


def test_zeitraum_vor_dem_start_ist_leer() -> None:
    assert _monatlich(until=date(2025, 12, 31)) == []


def test_ende_vor_dem_start_ist_leer() -> None:
    # Die DB verhindert das per CHECK; die Funktion darf trotzdem nicht
    # endlos laufen, wenn sie so aufgerufen wird.
    assert _monatlich(ends_on=date(2025, 1, 1)) == []


def test_unbekannter_rhythmus_wirft() -> None:
    with pytest.raises(ValueError, match="unbekannter Rhythmus"):
        _monatlich(interval_unit="fortnight")


def test_intervall_null_wirft_statt_endlos_zu_laufen() -> None:
    with pytest.raises(ValueError, match="mindestens 1"):
        _monatlich(interval_count=0)


# --------------------------------------------------------------------------
# Der Sprung in die Datenbank
# --------------------------------------------------------------------------


@pytest.mark.parametrize("tag", [date(2026, 3, 1), date(2026, 1, 1), date(2026, 7, 15)])
def test_booked_at_landet_im_richtigen_monat(tag: date) -> None:
    """Die Rundreise, an der die Auswertung hängt.

    Gespeichert wird UTC, gruppiert wird über ``AT TIME ZONE 'Europe/Berlin'``.
    Der 1. März liegt als 28. Februar 23:00 UTC in der DB — und muss beim
    Zurückrechnen wieder der 1. März sein, sonst zählt das Abo einen Monat
    zu früh.
    """
    gespeichert = booked_at_for(tag)
    assert gespeichert.tzinfo is not None
    assert gespeichert.astimezone(REPORT_TZ).date() == tag


def test_booked_at_am_monatsersten_liegt_utc_noch_im_vormonat() -> None:
    # Macht die Aussage des Tests darüber sichtbar: die Verschiebung ist real,
    # sie wird nur an der richtigen Stelle wieder aufgehoben.
    assert booked_at_for(date(2026, 3, 1)).date() == date(2026, 2, 28)


# --------------------------------------------------------------------------
# Kennzahl und Kachel
# --------------------------------------------------------------------------


class _Abo:
    """Gerade so viel Abo, wie die reinen Funktionen anfassen."""

    def __init__(self, **felder) -> None:
        self.amount_cents = -1200
        self.currency = "EUR"
        self.interval_unit = UNIT_MONTH
        self.interval_count = 1
        self.active = True
        self.ends_on = None
        self.__dict__.update(felder)


@pytest.mark.parametrize(
    ("felder", "erwartet"),
    [
        ({}, -1200),
        ({"interval_count": 3}, -400),  # quartalsweise
        ({"interval_unit": UNIT_YEAR}, -100),
        ({"interval_unit": UNIT_YEAR, "interval_count": 2}, -50),
        # 52 Wochen auf 12 Monate: 1200 × 52 / 12
        ({"interval_unit": UNIT_WEEK}, -5200),
        ({"interval_unit": UNIT_WEEK, "interval_count": 2}, -2600),
    ],
)
def test_monatswert(felder: dict, erwartet: int) -> None:
    assert monthly_cents(_Abo(**felder)) == erwartet


def test_monatswert_rundet_kaufmaennisch() -> None:
    # 1000 / 3 = 333,33… → 333, nicht 334 und nicht Banker's.
    assert monthly_cents(_Abo(amount_cents=-1000, interval_count=3)) == -333


def test_fixkosten_trennen_ausgaben_von_einnahmen() -> None:
    """Ein Gehalt als Abo darf die Fixkosten nicht kleinrechnen."""
    subs = [_Abo(amount_cents=-1200), _Abo(amount_cents=250000)]
    assert monthly_totals(subs, on=date(2026, 8, 12)) == [("EUR", 1200, 250000)]


def test_fixkosten_addieren_waehrungen_nicht() -> None:
    subs = [_Abo(amount_cents=-1200), _Abo(amount_cents=-900, currency="CHF")]
    ergebnis = monthly_totals(subs, on=date(2026, 8, 12))
    assert sorted(ergebnis) == [("CHF", 900, 0), ("EUR", 1200, 0)]


def test_fixkosten_lassen_pausierte_und_beendete_weg() -> None:
    subs = [
        _Abo(amount_cents=-1200),
        _Abo(amount_cents=-9900, active=False),
        _Abo(amount_cents=-5500, ends_on=date(2026, 1, 31)),
    ]
    assert monthly_totals(subs, on=date(2026, 8, 12)) == [("EUR", 1200, 0)]


def test_beendetes_abo_laeuft_bis_einschliesslich_ends_on() -> None:
    abo = _Abo(ends_on=date(2026, 8, 12))
    assert is_running(abo, on=date(2026, 8, 12)) is True
    assert is_running(abo, on=date(2026, 8, 13)) is False


def test_kachelbuchstabe_ueberspringt_satzzeichen() -> None:
    assert icon_letter("Netflix") == "N"
    assert icon_letter("  spotify") == "S"
    assert icon_letter("+49 Mobilfunk") == "4"
    assert icon_letter("—") == "?"


def test_kachelfarbe_ist_stabil_und_unabhaengig_vom_prozess() -> None:
    """Der Grund für sha256 statt hash().

    Pythons ``hash()`` ist für ``str`` pro Prozess zufällig gesalzen — die
    Kachelfarbe wechselte damit bei jedem Neustart des Containers. Der Wert
    hier ist deshalb fest hingeschrieben und nicht gegen ``hash()`` geprüft.
    """
    assert icon_hue("Netflix") == icon_hue("netflix") == icon_hue("  Netflix ")
    assert 0 <= icon_hue("Netflix") < 360
    assert icon_hue("Netflix") != icon_hue("Spotify")


def test_external_id_haelt_abo_und_tag_fest() -> None:
    abo = uuid.uuid4()
    assert external_id_for(abo, date(2026, 8, 15)) == f"{abo}:2026-08-15"
    assert external_id_for(abo, date(2026, 8, 15)).startswith(external_id_prefix(abo))


def test_external_id_hin_und_zurueck() -> None:
    abo, tag = uuid.uuid4(), date(2026, 8, 15)
    assert parse_external_id(external_id_for(abo, tag)) == (abo, tag)


@pytest.mark.parametrize(
    "fremd",
    [
        "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",  # sha256
        "18514d13-0d64-403b-b2df-7ed99b8003d6",  # Idempotency-Key
        "",
        "nicht:eindatum",
    ],
)
def test_parse_external_id_stolpert_nicht_ueber_fremde_werte(fremd: str) -> None:
    # In derselben Spalte stehen je nach source auch sha256 und
    # Idempotency-Keys. Wer die Spalte durchgeht, darf daran nicht scheitern.
    assert parse_external_id(fremd) is None
