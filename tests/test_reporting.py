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
from app import i18n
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


async def _report(
    session: AsyncSession,
    kind: str = "month",
    key: str = "2026-07",
    now: datetime | None = None,
):
    return await reporting.build_report(
        session, await owner_id(session), kind=kind, key=key, now=now
    )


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
# Saldoverlauf
# --------------------------------------------------------------------------- #


async def test_kurve_beginnt_beim_stand_vor_der_periode(session: AsyncSession) -> None:
    """Ohne den Startpunkt fängt jede Kurve bei der ersten Buchung des Monats an
    und behauptet einen Sprung aus dem Nichts, den es nicht gab."""
    await _book(session, at=datetime(2026, 6, 20, 10, 0, tzinfo=timezone.utc), cents=-5000)
    await _book(session, at=datetime(2026, 7, 10, 10, 0, tzinfo=timezone.utc), cents=-1000)

    curve = (await _report(session, key="2026-07")).saldo_curve

    assert curve.points[0].label == "davor"
    assert curve.points[0].saldo_cents == -5000
    assert curve.end_cents == -6000


async def test_kurve_endet_auf_dem_kumulierten_saldo(session: AsyncSession) -> None:
    """Der letzte Punkt ist die große Zahl in der Ringmitte.

    Zwei Elemente derselben Seite, die verschiedene Zahlen für dieselbe Sache
    zeigen, machen beide unbrauchbar.
    """
    await _book(session, at=datetime(2026, 5, 2, 9, 0, tzinfo=timezone.utc), cents=200000)
    await _book(session, at=NOW, cents=-1234)

    report = await _report(session, key="2026-07")

    assert report.saldo_curve.end_cents == report.cumulative_cents


async def test_kurve_ist_kumuliert_und_nicht_je_tag(session: AsyncSession) -> None:
    await _book(session, at=datetime(2026, 7, 3, 9, 0, tzinfo=timezone.utc), cents=-1000)
    await _book(session, at=datetime(2026, 7, 5, 9, 0, tzinfo=timezone.utc), cents=-500)

    points = {p.long_label: p for p in (await _report(session, key="2026-07")).saldo_curve.points}

    assert points["03.07.2026"].saldo_cents == -1000
    # Der 4. hat keine Buchung — der Saldo bleibt stehen, er fällt nicht auf null.
    assert points["04.07.2026"].saldo_cents == -1000
    assert points["04.07.2026"].delta_cents == 0
    assert points["05.07.2026"].saldo_cents == -1500
    assert points["05.07.2026"].delta_cents == -500


async def test_kurve_endet_heute_und_nicht_am_monatsende(session: AsyncSession) -> None:
    """Eine waagerechte Linie über die restlichen zwei Wochen sähe aus wie „da
    kommt nichts mehr" statt „das ist noch nicht passiert"."""
    await _book(session, at=NOW, cents=-1000)

    curve = (await _report(session, key="2026-07", now=NOW)).saldo_curve

    assert curve.points[-1].long_label == "15.07.2026"
    assert len(curve.points) == 16  # der Stand davor plus 15 Tage


async def test_abgelaufener_monat_geht_bis_zum_letzten_tag(session: AsyncSession) -> None:
    await _book(session, at=NOW, cents=-1000)

    curve = (await _report(session, key="2026-07")).saldo_curve

    assert len(curve.points) == 32
    assert curve.points[1].long_label == "01.07.2026"
    assert curve.points[-1].long_label == "31.07.2026"


async def test_jahresmodus_setzt_einen_punkt_je_monat(session: AsyncSession) -> None:
    await _book(session, at=datetime(2025, 3, 5, 10, 0, tzinfo=timezone.utc), cents=-1000)

    curve = (await _report(session, kind="year", key="2025")).saldo_curve

    assert [p.label for p in curve.points[1:]] == [
        i18n.month_name(m, "de", abbr=True) for m in range(1, 13)
    ]
    assert curve.points[3].saldo_cents == -1000  # davor, Jan, Feb, *Mär*


async def test_laufendes_jahr_endet_im_aktuellen_monat(session: AsyncSession) -> None:
    await _book(session, at=NOW, cents=-1000)

    curve = (await _report(session, kind="year", key="2026", now=NOW)).saldo_curve

    assert curve.points[-1].label == "Jul"
    assert len(curve.points) == 8  # der Stand davor plus Januar bis Juli


async def test_kurve_gruppiert_lokal(session: AsyncSession) -> None:
    """Dieselbe Falle wie bei den Monatsbalken, eine Ebene feiner: 23:30 UTC ist
    in Berlin schon der nächste Tag."""
    await _book(session, at=datetime(2026, 7, 9, 23, 30, tzinfo=timezone.utc), cents=-1000)

    points = {p.long_label: p for p in (await _report(session, key="2026-07")).saldo_curve.points}

    assert points["10.07.2026"].delta_cents == -1000
    assert points["09.07.2026"].delta_cents == 0


async def test_fremdwaehrung_taucht_in_der_kurve_nicht_auf(session: AsyncSession) -> None:
    await _book(session, at=NOW, cents=-1000)
    await _book(session, at=NOW, cents=-2000)
    await _book(session, at=NOW, cents=-9999, currency="CHF")

    curve = (await _report(session, key="2026-07")).saldo_curve

    assert curve.end_cents == -3000


async def test_leere_datenbank_hat_keine_kurve(session: AsyncSession) -> None:
    """Eine Linie, die durchweg auf null liegt, ist kein Verlauf."""
    curve = (await _report(session, key="2026-07")).saldo_curve

    assert curve.has_data is False


# --------------------------------------------------------------------------- #
# Kurvengeometrie
# --------------------------------------------------------------------------- #


async def test_hoeherer_saldo_liegt_weiter_oben(session: AsyncSession) -> None:
    """In SVG wächst y nach unten. Ein verdrehtes Vorzeichen hier zeigte den
    Verlauf gespiegelt — und das sähe völlig plausibel aus."""
    await _book(session, at=datetime(2026, 7, 3, 9, 0, tzinfo=timezone.utc), cents=10000)
    await _book(session, at=datetime(2026, 7, 5, 9, 0, tzinfo=timezone.utc), cents=-30000)

    points = {p.long_label: p for p in (await _report(session, key="2026-07")).saldo_curve.points}

    assert points["03.07.2026"].y < points["05.07.2026"].y


async def test_waagerechte_kurve_liegt_in_der_mitte(session: AsyncSession) -> None:
    """Ohne Spannweite gibt es kein „oben" und kein „unten" — und keine
    Division, die noch etwas bedeutet."""
    await _book(session, at=datetime(2026, 6, 20, 10, 0, tzinfo=timezone.utc), cents=-5000)

    curve = (await _report(session, key="2026-07")).saldo_curve

    assert curve.min_cents == curve.max_cents == -5000
    # Mitte des Zeichenbands, nicht Mitte des viewBox: unten liegt der Streifen
    # für die Datumsmarken, und dort hat die Linie nichts zu suchen.
    band = reporting.CURVE_HEIGHT - reporting.CURVE_PAD_TOP - reporting.CURVE_PAD_BOTTOM
    assert {p.y for p in curve.points} == {reporting.CURVE_PAD_TOP + band / 2}


async def test_nulllinie_nur_wenn_die_null_im_bild_liegt(session: AsyncSession) -> None:
    """Eine Nulllinie am unteren Rand zu zeichnen, wo in Wahrheit −50 € stehen,
    wäre genau die stille Falschaussage, die eine Grafik unbrauchbar macht."""
    await _book(session, at=datetime(2026, 6, 20, 10, 0, tzinfo=timezone.utc), cents=-5000)
    await _book(session, at=datetime(2026, 7, 5, 9, 0, tzinfo=timezone.utc), cents=-1000)

    ohne_null = (await _report(session, key="2026-07")).saldo_curve
    assert ohne_null.zero_y is None

    await _book(session, at=datetime(2026, 7, 20, 9, 0, tzinfo=timezone.utc), cents=20000)
    mit_null = (await _report(session, key="2026-07")).saldo_curve
    assert mit_null.zero_y is not None
    assert 0.0 < mit_null.zero_y < reporting.CURVE_HEIGHT


async def test_kurve_bleibt_im_bild(session: AsyncSession) -> None:
    await _book(session, at=datetime(2026, 7, 3, 9, 0, tzinfo=timezone.utc), cents=-123456)
    await _book(session, at=datetime(2026, 7, 20, 9, 0, tzinfo=timezone.utc), cents=98765)

    curve = (await _report(session, key="2026-07")).saldo_curve

    assert all(0.0 <= p.x <= reporting.CURVE_WIDTH for p in curve.points)
    assert all(reporting.CURVE_PAD_TOP <= p.y for p in curve.points)
    assert all(p.y <= reporting.CURVE_HEIGHT - reporting.CURVE_PAD_BOTTOM for p in curve.points)


async def test_datenpunkte_lassen_platz_an_beiden_raendern(session: AsyncSession) -> None:
    """Der Endpunkt-Kreis sitzt auf dem letzten Punkt. Läge der auf der Kante,
    hinge der halbe Kreis außerhalb des Blocks."""
    await _book(session, at=NOW, cents=-1000)

    curve = (await _report(session, key="2026-07")).saldo_curve

    assert curve.points[0].x == reporting.CURVE_INSET_X
    assert curve.points[-1].x == reporting.CURVE_WIDTH - reporting.CURVE_INSET_X


async def test_linie_und_flaeche_laufen_bis_an_beide_kanten(session: AsyncSession) -> None:
    """Eine Kurve, die exakt am letzten Datenpunkt aufhört, sieht abgeschnitten
    aus. Der waagerechte Auslauf schließt sie an den Blockrand an."""
    await _book(session, at=NOW, cents=-1000)

    curve = (await _report(session, key="2026-07")).saldo_curve

    assert curve.line.startswith("0,")
    assert curve.line.endswith(f",{curve.points[-1].y}")
    assert " 100,100 Z" in curve.area
    assert curve.area.startswith("M 0,100 ")


async def test_datumsmarken_sind_begrenzt_und_lassen_den_startpunkt_aus(
    session: AsyncSession,
) -> None:
    await _book(session, at=NOW, cents=-1000)

    curve = (await _report(session, key="2026-07")).saldo_curve

    assert len(curve.ticks) <= reporting.CURVE_MAX_TICKS
    # „davor" ist kein Tag der Periode und gehört nicht unter die Achse.
    assert all(t.label != "davor" for t in curve.ticks)
    assert curve.ticks[0].label == "1."
    assert curve.ticks[-1].label == "31."


async def test_laufende_periode_beschriftet_den_letzten_punkt_mit_heute(
    session: AsyncSession,
) -> None:
    await _book(session, at=NOW, cents=-1000)

    laufend = (await _report(session, key="2026-07", now=NOW)).saldo_curve
    vorbei = (await _report(session, key="2026-07")).saldo_curve

    assert laufend.end_label == "Heute"
    # Der Juli ist längst um — „Heute" auf dem 31. wäre schlicht falsch.
    assert vorbei.end_label == "31."


# --------------------------------------------------------------------------- #
# Die große Zahl im Kopfblock
# --------------------------------------------------------------------------- #


async def test_saldo_delta_vergleicht_saldo_mit_saldo(session: AsyncSession) -> None:
    """Unter der großen Zahl steht die Veränderung *dieser* Zahl.

    Die Ausgabendifferenz daruntersetzen hieße, auf eine andere Kennzahl zu
    zeigen als die, unter der sie steht.
    """
    await _book(session, at=datetime(2026, 6, 10, 12, 0, tzinfo=timezone.utc), cents=-1000)
    await _book(session, at=datetime(2026, 6, 11, 12, 0, tzinfo=timezone.utc), cents=5000)
    await _book(session, at=NOW, cents=-2500)

    report = await _report(session, key="2026-07")

    assert report.prev_saldo_cents == 4000
    assert report.saldo_cents == -2500
    assert report.saldo_delta_cents == -6500
    # Die Ausgabendifferenz ist eine andere Zahl und bleibt es.
    assert report.expense_delta_cents == 1500


async def test_saldo_delta_ohne_vorperiode_ist_none(session: AsyncSession) -> None:
    await _book(session, at=NOW, cents=-2500)

    assert (await _report(session, key="2026-07")).saldo_delta_cents is None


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


async def test_kopfblock_zeigt_die_kurve_und_ihren_tabellenzwilling(
    web_client: AsyncClient, session: AsyncSession
) -> None:
    await _book(session, at=NOW, cents=-1234)

    page = (await web_client.get("/?zeitraum=monat&p=2026-07")).text

    assert 'class="head-chart' in page
    assert 'class="head-point"' in page
    # Der Tabellenzwilling, ohne den die Grafik die einzige Quelle wäre.
    assert "Saldoverlauf · Juli 2026" in page


async def test_kopfblock_traegt_die_navigation(
    web_client: AsyncClient, session: AsyncSession
) -> None:
    """Die Navigation steht im dunklen Block, nicht darüber — und *nur* dort.

    Zweimal gerendert wäre sie zweimal in der Tastaturreihenfolge.
    """
    await _book(session, at=NOW, cents=-1234)

    page = (await web_client.get("/?zeitraum=monat&p=2026-07")).text

    assert page.count("<nav>") == 1
    assert page.index('class="head"') < page.index("<nav>")


async def test_grosse_zahl_ist_der_saldo_mit_veraenderung(
    web_client: AsyncClient, session: AsyncSession
) -> None:
    await _book(session, at=datetime(2026, 6, 10, 12, 0, tzinfo=timezone.utc), cents=-1000)
    await _book(session, at=NOW, cents=-2500)

    page = (await web_client.get("/?zeitraum=monat&p=2026-07")).text

    assert 'class="head-value">-25,00 EUR' in page
    # Der Saldo fiel von −10,00 auf −25,00 — also 15,00 schlechter.
    assert "15,00 EUR" in page
    assert "gegenüber dem Vormonat" in page


async def test_seite_laesst_die_kurve_ohne_daten_weg(web_client: AsyncClient) -> None:
    response = await web_client.get("/?zeitraum=monat&p=2026-07")

    assert response.status_code == 200
    assert 'class="head-point"' not in response.text
    # Der Block bleibt stehen, nur flach — sonst klappte die Seite oben zu.
    assert "head-chart flat" in response.text


async def test_alte_adresse_leitet_mit_parametern_um(client: AsyncClient) -> None:
    """Ein Lesezeichen auf ``/auswertung`` darf den Zeitraum nicht verlieren."""
    response = await client.get("/auswertung?zeitraum=jahr&p=2026", follow_redirects=False)

    assert response.status_code == 307
    assert response.headers["location"] == "/?zeitraum=jahr&p=2026"

    ohne_parameter = await client.get("/auswertung", follow_redirects=False)
    assert ohne_parameter.headers["location"] == "/"


# --------------------------------------------------------------------------- #
# Geteilte Kosten in der Auswertung
# --------------------------------------------------------------------------- #
#
# Die Buchung bleibt beim Ersteller, die *Zahl* wird geteilt: was der eine
# weniger zählt, zählt der andere mehr. Deshalb prüft hier fast jeder Test
# beide Seiten — eine Drehung zu viel, und der Haushalt hätte doppelt so viel
# ausgegeben wie bezahlt.


async def _teilen(
    session: AsyncSession,
    transaction: Transaction,
    mode: str = "even",
    line_items: list | None = None,
):
    from app.services import shares as share_service
    from app.services import users as user_service

    from tests.conftest import OTHER_HANDLE

    andere = await user_service.by_handle(session, OTHER_HANDLE)
    return await share_service.create_share(
        session,
        transaction,
        andere,
        mode=mode,
        line_item_ids=[i.id for i in line_items] if line_items else None,
    )


async def _fremd_report(session: AsyncSession, key: str = "2026-07"):
    from app.services import users as user_service

    from tests.conftest import OTHER_HANDLE

    andere = await user_service.by_handle(session, OTHER_HANDLE)
    return await reporting.build_report(session, andere.id, kind="month", key=key)


async def test_geteilte_ausgabe_zaehlt_nur_zur_haelfte(session: AsyncSession) -> None:
    tx = await _book(session, at=NOW, cents=-2000)
    await _teilen(session, tx)

    report = await _report(session)

    assert report.expense_cents == 1000
    assert report.cumulative_cents == -1000


async def test_der_gegenpart_bekommt_die_andere_haelfte(session: AsyncSession) -> None:
    """Zusammen ergeben beide Seiten wieder den ganzen Einkauf."""
    tx = await _book(session, at=NOW, cents=-2000)
    await _teilen(session, tx)

    meins = await _report(session)
    fremd = await _fremd_report(session)

    assert fremd.expense_cents == 1000
    assert fremd.transaction_count == 1
    assert meins.expense_cents + fremd.expense_cents == 2000


async def test_uebernommener_anteil_landet_in_der_richtigen_kategorie(
    session: AsyncSession,
) -> None:
    """Der Ring des Gegenparts kennt die Kategorie der fremden Buchung."""
    tx = await _book(session, at=NOW, cents=-2000, category="Lebensmittel")
    await _teilen(session, tx)

    fremd = await _fremd_report(session)

    assert [(s.label, s.cents) for s in fremd.categories] == [("Lebensmittel", 1000)]


async def test_geteilte_elemente_kuerzen_die_warengruppe(session: AsyncSession) -> None:
    """Wer den Käse teilt, hat halb so viel Käse gekauft — der Rest bleibt ganz."""
    tx = await _book(
        session, at=NOW, cents=-1000, items=[("Käse", -600), ("Obst", -400)]
    )
    kaese = next(i for i in tx.line_items if i.category == "Käse")
    await _teilen(session, tx, line_items=[kaese])

    slice_ = (await _report(session)).categories[0]

    assert {g.label: g.cents for g in slice_.groups} == {"Käse": 300, "Obst": 400}
    # Die Klammer, an der alles hängt: die Aufschlüsselung geht auf das Segment auf.
    assert sum(g.cents for g in slice_.groups) == slice_.cents == 700


async def test_gegenpart_sieht_nur_die_geteilte_warengruppe(
    session: AsyncSession,
) -> None:
    tx = await _book(
        session, at=NOW, cents=-1000, items=[("Käse", -600), ("Obst", -400)]
    )
    kaese = next(i for i in tx.line_items if i.category == "Käse")
    await _teilen(session, tx, line_items=[kaese])

    slice_ = (await _fremd_report(session)).categories[0]

    assert {g.label: g.cents for g in slice_.groups} == {"Käse": 300}
    assert sum(g.cents for g in slice_.groups) == slice_.cents == 300


async def test_beglichener_posten_bleibt_in_der_auswertung(
    session: AsyncSession,
) -> None:
    """Bezahlt zu haben ändert nichts daran, dass die Ausgabe stattfand."""
    from app.services import shares as share_service
    from app.services import users as user_service

    from tests.conftest import OTHER_HANDLE

    tx = await _book(session, at=NOW, cents=-2000)
    share = await _teilen(session, tx)
    await share_service.settle(
        session, share, await user_service.by_handle(session, OTHER_HANDLE)
    )

    assert (await _report(session)).expense_cents == 1000
    assert (await _fremd_report(session)).expense_cents == 1000
