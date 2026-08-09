"""Auswertung: Periodengrenzen, Währungstrennung und Aufschlüsselung.

Der teuerste Fehler auf dieser Seite ist keiner, der auffällt — eine Buchung,
die im falschen Monat landet, oder eine Aufschlüsselung, die weniger zeigt als
der Ring behauptet. Genau darauf zielen die Tests hier.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.line_item import LineItem
from app.models.transaction import SOURCE_MANUAL, Transaction
from app.services import reporting
from tests.conftest import owner_id

NOW = datetime(2026, 7, 15, 12, 0, tzinfo=timezone.utc)


async def _book(
    session: AsyncSession,
    *,
    at: datetime,
    cents: int,
    category: str | None = "Lebensmittel",
    merchant: str | None = "Rewe",
    currency: str = "EUR",
    items: list[tuple[str | None, int]] | None = None,
) -> Transaction:
    """Eine Buchung direkt in die DB. ``items`` sind (Warengruppe, Cent)."""
    transaction = Transaction(
        user_id=await owner_id(session),
        booked_at=at,
        merchant=merchant,
        amount_cents=cents,
        currency=currency,
        category=category,
        source=SOURCE_MANUAL,
        line_items=[
            LineItem(name=f"Zeile {i}", category=group, total_cents=total, position=i)
            for i, (group, total) in enumerate(items or [])
        ],
    )
    session.add(transaction)
    await session.commit()
    return transaction


async def _report(session: AsyncSession, kind: str = "month", key: str = "2026-07"):
    return await reporting.build_report(session, await owner_id(session), kind=kind, key=key)


# --------------------------------------------------------------------------- #
# Periodengrenzen
# --------------------------------------------------------------------------- #


def test_monatsgrenze_liegt_in_berliner_zeit() -> None:
    period = reporting.resolve_period("month", "2026-07", now=NOW)
    # Juli in Berlin ist UTC+2, der Monat beginnt also am 30.06. um 22:00 UTC.
    assert period.start == datetime(2026, 6, 30, 22, 0, tzinfo=timezone.utc)
    assert period.end == datetime(2026, 7, 31, 22, 0, tzinfo=timezone.utc)


def test_jahresgrenze_liegt_in_berliner_zeit() -> None:
    period = reporting.resolve_period("year", "2026", now=NOW)
    assert period.start == datetime(2025, 12, 31, 23, 0, tzinfo=timezone.utc)
    assert period.end == datetime(2026, 12, 31, 23, 0, tzinfo=timezone.utc)


async def test_buchung_kurz_nach_mitternacht_faellt_in_den_neuen_monat(
    session: AsyncSession,
) -> None:
    """Der Fehler, den UTC-Gruppierung still produziert.

    28.02.2026 23:30 UTC ist in Berlin bereits der 1. März, 00:30.
    """
    await _book(session, at=datetime(2026, 2, 28, 23, 30, tzinfo=timezone.utc), cents=-1000)

    februar = await _report(session, key="2026-02")
    maerz = await _report(session, key="2026-03")

    assert februar.expense_cents == 0
    assert maerz.expense_cents == 1000


def test_kein_weiterblaettern_in_die_zukunft() -> None:
    laufend = reporting.resolve_period("month", "2026-07", now=NOW)
    vergangen = reporting.resolve_period("month", "2026-05", now=NOW)

    assert laufend.next_key is None
    assert vergangen.next_key == "2026-06"


def test_elapsed_days_zaehlt_im_laufenden_monat_nur_bis_heute() -> None:
    laufend = reporting.resolve_period("month", "2026-07", now=NOW)
    abgeschlossen = reporting.resolve_period("month", "2026-06", now=NOW)

    assert laufend.elapsed_days == 15  # der 15. ist angefangen
    assert abgeschlossen.elapsed_days == 30


def test_unbrauchbarer_parameter_faellt_auf_den_laufenden_monat_zurueck() -> None:
    for key in ("quatsch", "2026-13", "", "2026-"):
        period = reporting.resolve_period("month", key, now=NOW)
        assert period.key == "2026-07", key


# --------------------------------------------------------------------------- #
# Summen
# --------------------------------------------------------------------------- #


async def test_einnahmen_und_ausgaben_werden_getrennt(session: AsyncSession) -> None:
    await _book(session, at=NOW, cents=-2500)
    await _book(session, at=NOW, cents=-1000)
    await _book(session, at=NOW, cents=180000, category="Gehalt", merchant=None)

    report = await _report(session)

    # Ausgaben sind hier positiv — die Seite fragt "wohin geht das Geld".
    assert report.expense_cents == 3500
    assert report.income_cents == 180000
    assert report.saldo_cents == 176500
    assert report.transaction_count == 3


async def test_kumulierter_saldo_geht_ueber_die_periode_hinaus(session: AsyncSession) -> None:
    await _book(session, at=datetime(2026, 1, 10, 12, 0, tzinfo=timezone.utc), cents=-5000)
    await _book(session, at=NOW, cents=-1000)

    report = await _report(session)

    assert report.expense_cents == 1000  # nur Juli
    assert report.cumulative_cents == -6000  # alles
    assert report.first_booked_at is not None
    assert report.first_booked_at.month == 1


async def test_durchschnitt_pro_tag_nutzt_die_angefangenen_tage(session: AsyncSession) -> None:
    await _book(session, at=datetime(2026, 6, 5, 12, 0, tzinfo=timezone.utc), cents=-3000)

    report = await _report(session, key="2026-06")

    # 30,00 € auf 30 Tage.
    assert report.period.elapsed_days == 30
    assert report.avg_expense_cents == 100


async def test_delta_ohne_vorperiode_ist_none(session: AsyncSession) -> None:
    await _book(session, at=NOW, cents=-1000)
    assert (await _report(session)).expense_delta_cents is None


async def test_delta_gegen_die_vorperiode(session: AsyncSession) -> None:
    await _book(session, at=datetime(2026, 6, 10, 12, 0, tzinfo=timezone.utc), cents=-1000)
    await _book(session, at=NOW, cents=-2500)

    assert (await _report(session)).expense_delta_cents == 1500


# --------------------------------------------------------------------------- #
# Währungen
# --------------------------------------------------------------------------- #


async def test_fremdwaehrung_wird_nicht_mitaddiert(session: AsyncSession) -> None:
    await _book(session, at=NOW, cents=-1000)
    await _book(session, at=NOW, cents=-2000)
    await _book(session, at=NOW, cents=-9999, currency="CHF")

    report = await _report(session)

    assert report.currency == "EUR"
    assert report.expense_cents == 3000  # die CHF-Buchung fehlt hier bewusst
    assert report.other_currencies == (("CHF", -9999),)


async def test_leitwaehrung_ist_die_haeufigste_nicht_die_groesste(session: AsyncSession) -> None:
    await _book(session, at=NOW, cents=-100)
    await _book(session, at=NOW, cents=-100)
    await _book(session, at=NOW, cents=-500000, currency="CHF")

    assert (await _report(session)).currency == "EUR"


# --------------------------------------------------------------------------- #
# Ring
# --------------------------------------------------------------------------- #


async def test_anteile_summieren_sich_auf_hundert(session: AsyncSession) -> None:
    for category in ("A", "B", "C"):
        await _book(session, at=NOW, cents=-1000, category=category)

    report = await _report(session)

    # Drei Drittel gehen nicht glatt auf — der letzte Anteil trägt die Differenz.
    assert sum(s.share for s in report.categories) == Decimal("100.0")


async def test_ab_dem_sechsten_wird_gebuendelt(session: AsyncSession) -> None:
    for index in range(8):
        await _book(session, at=NOW, cents=-(1000 - index), category=f"K{index}")

    report = await _report(session)

    assert len(report.categories) == reporting.RING_SLOTS + 1
    rest = report.categories[-1]
    assert rest.label == "Sonstiges"
    assert rest.color == "var(--ring-rest)"
    # Der Sammelposten trägt genau die beiden übrigen Kategorien.
    assert rest.cents == (1000 - 5) + (1000 - 6) + (1000 - 7)


async def test_ohne_kategorie_bekommt_eine_beschriftung(session: AsyncSession) -> None:
    await _book(session, at=NOW, cents=-1000, category=None)
    assert (await _report(session)).categories[0].label == "ohne Kategorie"


async def test_einnahmen_landen_nicht_im_ring(session: AsyncSession) -> None:
    await _book(session, at=NOW, cents=-1000)
    await _book(session, at=NOW, cents=50000, category="Gehalt")

    labels = [s.label for s in (await _report(session)).categories]
    assert labels == ["Lebensmittel"]


async def test_leere_periode_liefert_einen_leeren_bericht(session: AsyncSession) -> None:
    report = await _report(session)

    assert report.has_data is False
    assert report.categories == ()
    assert report.expense_cents == 0
    assert report.avg_expense_cents == 0  # keine Division durch null
    assert report.month_peak_cents == 0


# --------------------------------------------------------------------------- #
# Aufschlüsselung
# --------------------------------------------------------------------------- #


async def test_warengruppen_gehen_auf_die_kategoriesumme_auf(session: AsyncSession) -> None:
    await _book(
        session,
        at=NOW,
        cents=-1000,
        items=[("Käse", -600), ("Obst", -400)],
    )

    slice_ = (await _report(session)).categories[0]

    assert {g.label: g.cents for g in slice_.groups} == {"Käse": 600, "Obst": 400}
    assert sum(g.cents for g in slice_.groups) == slice_.cents


async def test_buchung_ohne_positionen_bekommt_einen_eigenen_eimer(
    session: AsyncSession,
) -> None:
    """Sonst fehlte im Fenster genau der Teil, den die Positionen nicht erklären."""
    await _book(session, at=NOW, cents=-1000, items=[("Käse", -1000)])
    await _book(session, at=NOW, cents=-400, items=None)

    slice_ = (await _report(session)).categories[0]

    assert {g.label: g.cents for g in slice_.groups} == {"Käse": 1000, "ohne Elemente": 400}
    assert sum(g.cents for g in slice_.groups) == slice_.cents == 1400


async def test_position_ohne_warengruppe_wird_benannt(session: AsyncSession) -> None:
    await _book(session, at=NOW, cents=-1000, items=[("Käse", -600), (None, -400)])

    groups = {g.label: g.cents for g in (await _report(session)).categories[0].groups}
    assert groups == {"Käse": 600, "ohne Warengruppe": 400}


async def test_gutschrift_bleibt_als_rueckfluss_sichtbar(session: AsyncSession) -> None:
    """Pfandrückgabe ist eine positive Position in einer Ausgabenbuchung."""
    await _book(session, at=NOW, cents=-800, items=[("Getränke", -1050), ("Pfand", 250)])

    groups = {g.label: g.cents for g in (await _report(session)).categories[0].groups}
    assert groups == {"Getränke": 1050, "Pfand": -250}


async def test_positionen_ohne_betrag_landen_im_restposten(session: AsyncSession) -> None:
    await _book(session, at=NOW, cents=-1000, items=[("Käse", -600), ("Obst", None)])

    slice_ = (await _report(session)).categories[0]

    assert {g.label: g.cents for g in slice_.groups} == {"Käse": 600, "nicht zugeordnet": 400}
    assert sum(g.cents for g in slice_.groups) == slice_.cents


async def test_top_warengruppen_ignorieren_die_leerstelle(session: AsyncSession) -> None:
    await _book(session, at=NOW, cents=-1000, items=[("Käse", -600), (None, -400)])

    assert [(g.label, g.cents) for g in (await _report(session)).groups] == [("Käse", 600)]


async def test_top_haendler_zaehlt_buchungen_mit(session: AsyncSession) -> None:
    await _book(session, at=NOW, cents=-1000, merchant="Lidl")
    await _book(session, at=NOW, cents=-500, merchant="Lidl")
    await _book(session, at=NOW, cents=-2000, merchant="Edeka")

    merchants = [(r.label, r.cents, r.count) for r in (await _report(session)).merchants]
    assert merchants == [("Edeka", 2000, 1), ("Lidl", 1500, 2)]


# --------------------------------------------------------------------------- #
# Monatsbalken
# --------------------------------------------------------------------------- #


async def test_monatsbalken_enden_mit_der_periode(session: AsyncSession) -> None:
    """Der gewählte Monat steht im Verlauf mit drin — sonst zeigt die Grafik
    alles außer dem, was man gerade ansieht."""
    report = await _report(session, key="2026-07")

    keys = [m.key for m in report.months]
    assert len(keys) == reporting.MONTH_COUNT
    assert keys[-1] == "2026-07"
    assert keys[0] == "2025-08"


async def test_monatsbalken_gruppieren_lokal(session: AsyncSession) -> None:
    await _book(session, at=datetime(2026, 2, 28, 23, 30, tzinfo=timezone.utc), cents=-1000)

    months = {m.key: m.expense_cents for m in (await _report(session, key="2026-07")).months}
    assert months["2026-03"] == 1000
    assert months["2026-02"] == 0


async def test_jahresansicht_zeigt_die_zwoelf_monate_des_jahres(
    session: AsyncSession,
) -> None:
    report = await _report(session, kind="year", key="2026")
    keys = [m.key for m in report.months]
    assert keys[0] == "2026-01"
    assert keys[-1] == "2026-12"


# --------------------------------------------------------------------------- #
# Seite
# --------------------------------------------------------------------------- #


async def test_seite_rendert_mit_sitzung(web_client: AsyncClient, session: AsyncSession) -> None:
    await _book(session, at=NOW, cents=-1234, items=[("Käse", -1234)])

    response = await web_client.get("/?zeitraum=monat&p=2026-07")

    assert response.status_code == 200
    assert "Auswertung" in response.text
    assert "12,34 EUR" in response.text


async def test_seite_haelt_leere_datenbank_aus(web_client: AsyncClient) -> None:
    response = await web_client.get("/")
    assert response.status_code == 200


async def test_seite_haelt_muell_in_den_parametern_aus(web_client: AsyncClient) -> None:
    response = await web_client.get("/?zeitraum=quatsch&p=nochmehrquatsch")
    assert response.status_code == 200


async def test_alte_adresse_leitet_mit_parametern_um(client: AsyncClient) -> None:
    """Ein Lesezeichen auf ``/auswertung`` darf den Zeitraum nicht verlieren."""
    response = await client.get("/auswertung?zeitraum=jahr&p=2026", follow_redirects=False)

    assert response.status_code == 307
    assert response.headers["location"] == "/?zeitraum=jahr&p=2026"

    ohne_parameter = await client.get("/auswertung", follow_redirects=False)
    assert ohne_parameter.headers["location"] == "/"
