"""Die Zeitzone am Konto: Anzeige **und** Periodengrenzen.

Der teure Fehler wäre hier eine Halbheit. Dreht man nur die Anzeige, steht eine
Buchung sichtbar am 2. März und zählt im Februar mit — genau die stille
Falschaussage, gegen die die Auswertung sonst überall abgesichert ist. Deshalb
prüfen die Tests beide Seiten gegen **dieselbe** Buchung.

Gespeichert wird und bleibt UTC. Was diese Einstellung ändert, ist
ausschließlich, wie ein Zeitstempel gelesen wird.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import SOURCE_MANUAL, Transaction
from app.services import reporting, subscriptions, timezones
from tests.conftest import AUTH, TEST_HANDLE, owner_id

# 28.02.2026 23:30 UTC. In Berlin ist das der 1. März, 00:30 — der Fall, der
# im Kapitel „Monatsgrenzen sind menschlich" steht. In Auckland ist es bereits
# der 1. März, 12:30; in UTC selbst noch der 28. Februar.
NACHTS = datetime(2026, 2, 28, 23, 30, tzinfo=timezone.utc)
NOW = datetime(2026, 3, 15, 12, 0, tzinfo=timezone.utc)


async def _stelle_zone(session: AsyncSession, name: str) -> None:
    from app.services import users as user_service

    user = await user_service.by_handle(session, TEST_HANDLE)
    user.timezone = name
    await session.commit()


async def _book(session: AsyncSession, at: datetime, cents: int = -1000) -> Transaction:
    transaction = Transaction(
        user_id=await owner_id(session),
        booked_at=at,
        merchant="Rewe",
        amount_cents=cents,
        currency="EUR",
        category="Lebensmittel",
        source=SOURCE_MANUAL,
    )
    session.add(transaction)
    await session.commit()
    return transaction


class TestVokabular:
    def test_bekannte_zonen_gelten(self) -> None:
        assert timezones.is_valid("Europe/Berlin")
        assert timezones.is_valid("Pacific/Auckland")
        assert timezones.is_valid("UTC")

    def test_erfundene_zonen_nicht(self) -> None:
        assert not timezones.is_valid("Europa/Berlin")
        assert not timezones.is_valid("")

    def test_lesen_ist_nachsichtig(self) -> None:
        """Ein kaputter Wert in einer alten Zeile darf keine Seite abräumen."""
        assert timezones.normalize("Mordor/Barad-dur") == timezones.DEFAULT_TIMEZONE
        assert timezones.normalize(None) == timezones.DEFAULT_TIMEZONE
        assert timezones.normalize("Asia/Tokyo") == "Asia/Tokyo"

    def test_die_vorgabe_ist_die_alte_konstante(self) -> None:
        """Ein Konto, das nie etwas einstellt, verhält sich wie vor 0011.

        Alles andere wäre eine stille Verschiebung der Monatsgrenzen für
        jemanden, der nichts geändert hat — und damit andere Zahlen in jeder
        Auswertung der Vergangenheit.
        """
        assert timezones.DEFAULT_TIMEZONE == "Europe/Berlin"
        assert reporting.REPORT_TZ_NAME == timezones.DEFAULT_TIMEZONE

    def test_die_auswahlliste_ist_echt(self) -> None:
        for name in timezones.COMMON_TIMEZONES:
            assert timezones.is_valid(name), name


class TestPeriodengrenzen:
    def test_die_grenze_folgt_der_zone(self) -> None:
        berlin = reporting.resolve_period("month", "2026-03", now=NOW)
        auckland = reporting.resolve_period("month", "2026-03", now=NOW, tz_name="Pacific/Auckland")
        utc = reporting.resolve_period("month", "2026-03", now=NOW, tz_name="UTC")

        assert berlin.start == datetime(2026, 2, 28, 23, 0, tzinfo=timezone.utc)
        assert auckland.start == datetime(2026, 2, 28, 11, 0, tzinfo=timezone.utc)
        assert utc.start == datetime(2026, 3, 1, 0, 0, tzinfo=timezone.utc)

    def test_die_zone_reist_in_der_periode_mit(self) -> None:
        """Wie ``lang``: jedes Aggregat bekommt ohnehin die Periode.

        Ein zweiter Weg für dieselbe Information wäre genau die Stelle, an der
        ein Balken eine andere Monatsgrenze benutzt als die Zahl daneben.
        """
        period = reporting.resolve_period("month", "2026-03", now=NOW, tz_name="Asia/Tokyo")
        assert period.tz_name == "Asia/Tokyo"
        assert period.tz.key == "Asia/Tokyo"

    def test_eine_unbekannte_zone_faellt_still_zurueck(self) -> None:
        """Die Seite ist eine Anzeige — ein 422 für einen kaputten Wert hilft niemandem."""
        period = reporting.resolve_period("month", "2026-03", now=NOW, tz_name="Mordor/Barad-dur")
        assert period.tz_name == timezones.DEFAULT_TIMEZONE

    def test_die_vorperiode_behaelt_die_zone(self) -> None:
        """Sonst verglichen die Kennzahlen zwei verschieden abgesteckte Monate."""
        period = reporting.resolve_period("month", "2026-03", now=NOW, tz_name="Asia/Tokyo")
        vorher = reporting._previous_period(period)
        assert vorher.tz_name == "Asia/Tokyo"


class TestAuswertung:
    async def test_dieselbe_buchung_faellt_je_nach_zone_in_einen_anderen_monat(
        self, session: AsyncSession
    ) -> None:
        """Der Kern der Sache, an **einer** Buchung geprüft.

        28.02. 23:30 UTC ist in Berlin der 1. März und in UTC noch der Februar.
        Beides ist richtig — falsch wäre nur, wenn die Anzeige das eine und die
        Summe das andere behauptete.
        """
        await _book(session, NACHTS, cents=-2500)
        uid = await owner_id(session)

        maerz_berlin = await reporting.build_report(
            session, uid, kind="month", key="2026-03", now=NOW
        )
        maerz_utc = await reporting.build_report(
            session, uid, kind="month", key="2026-03", now=NOW, tz_name="UTC"
        )
        februar_utc = await reporting.build_report(
            session, uid, kind="month", key="2026-02", now=NOW, tz_name="UTC"
        )

        assert maerz_berlin.expense_cents == 2500
        assert maerz_utc.expense_cents == 0
        assert februar_utc.expense_cents == 2500

    async def test_die_monatsbalken_gruppieren_in_derselben_zone(
        self, session: AsyncSession
    ) -> None:
        """Balken und Kennzahl dürfen nicht verschieden gruppieren.

        Das ist der Fall, den ``func.timezone(period.tz_name, …)`` abdeckt: die
        Gruppierung passiert in SQL, die Periodengrenze in Python, und beide
        müssen dieselbe Zone benutzen.
        """
        await _book(session, NACHTS, cents=-2500)
        uid = await owner_id(session)

        berlin = await reporting.build_report(session, uid, kind="year", key="2026", now=NOW)
        utc = await reporting.build_report(
            session, uid, kind="year", key="2026", now=NOW, tz_name="UTC"
        )

        def monat(report, key: str) -> int:
            return next(b.expense_cents for b in report.months if b.key == key)

        assert monat(berlin, "2026-03") == 2500
        assert monat(berlin, "2026-02") == 0
        assert monat(utc, "2026-02") == 2500
        assert monat(utc, "2026-03") == 0


class TestAbos:
    def test_die_faelligkeit_wird_lokale_mitternacht(self) -> None:
        """Sonst läge jedes Abo vom Monatsersten einen Monat zu früh.

        Die Rundreise ist genau die, die die Monatsbalken ohnehin machen —
        deshalb ist es dieselbe Zone und keine eigene.
        """
        faellig = date(2026, 3, 1)
        assert subscriptions.booked_at_for(faellig) == datetime(
            2026, 2, 28, 23, 0, tzinfo=timezone.utc
        )
        assert subscriptions.booked_at_for(faellig, "UTC") == datetime(
            2026, 3, 1, 0, 0, tzinfo=timezone.utc
        )
        assert subscriptions.booked_at_for(faellig, "Pacific/Auckland") == datetime(
            2026, 2, 28, 11, 0, tzinfo=timezone.utc
        )

    def test_heute_haengt_an_der_zone(self) -> None:
        """Um 00:30 Ortszeit ist in UTC noch gestern — ein Abo dürfte sonst nicht buchen."""
        assert subscriptions.today_local(NACHTS) == date(2026, 3, 1)
        assert subscriptions.today_local(NACHTS, "UTC") == date(2026, 2, 28)

    async def test_eine_abo_buchung_landet_im_monat_ihrer_zone(
        self, client: AsyncClient, session: AsyncSession
    ) -> None:
        """Der Zusammenhang, der die zwei Schichten aneinanderbindet.

        Die Buchung entsteht mit ``booked_at_for`` und wird von der Auswertung
        über ``AT TIME ZONE`` wieder gelesen. Stimmten die Zonen nicht überein,
        stünde ein Abo vom Monatsersten in der einen Ansicht im März und in der
        anderen im Februar.
        """
        await _stelle_zone(session, "UTC")
        res = await client.post(
            "/api/subscriptions",
            headers=AUTH,
            json={
                "name": "Strom",
                "amount_cents": -4500,
                "interval_unit": "month",
                "starts_on": "2026-03-01",
                "ends_on": "2026-03-01",
            },
        )
        assert res.status_code == 201

        await client.post("/api/subscriptions/catch-up", headers=AUTH)

        uid = await owner_id(session)
        maerz = await reporting.build_report(
            session, uid, kind="month", key="2026-03", now=NOW, tz_name="UTC"
        )
        assert maerz.expense_cents == 4500


class TestApi:
    async def test_umstellen_und_auslesen(self, client: AsyncClient) -> None:
        res = await client.post("/api/me/timezone", headers=AUTH, json={"timezone": "Asia/Tokyo"})
        assert res.status_code == 200
        assert res.json()["timezone"] == "Asia/Tokyo"

        me = await client.get("/api/me", headers=AUTH)
        assert me.json()["timezone"] == "Asia/Tokyo"

    @pytest.mark.parametrize("wert", ["Europa/Berlin", "Berlin", "x" * 40])
    async def test_unbekannte_zone_ist_422(self, client: AsyncClient, wert: str) -> None:
        """Hart beim Schreiben, nachsichtig beim Lesen.

        Eine Auswahl, die stumm etwas anderes speichert, als sie anzeigt, ist
        schlimmer als eine Fehlermeldung — dieselbe Regel wie bei der Sprache.
        """
        res = await client.post("/api/me/timezone", headers=AUTH, json={"timezone": wert})
        assert res.status_code == 422

    async def test_die_exotische_zone_geht_ueber_die_api(self, client: AsyncClient) -> None:
        """Die kurze Liste im Formular ist eine Bequemlichkeit, keine Grenze."""
        assert "Pacific/Chatham" not in timezones.COMMON_TIMEZONES
        res = await client.post(
            "/api/me/timezone", headers=AUTH, json={"timezone": "Pacific/Chatham"}
        )
        assert res.status_code == 200


class TestAnzeige:
    async def test_die_buchungsliste_zeigt_ortszeit(
        self, client: AsyncClient, web_client: AsyncClient, session: AsyncSession
    ) -> None:
        """Dieselbe Buchung, zwei Zonen, zwei Daten — beide richtig."""
        await _book(session, NACHTS, cents=-2500)

        await _stelle_zone(session, "UTC")
        assert "28.02.2026 23:30" in (await web_client.get("/buchungen")).text

        await _stelle_zone(session, "Europe/Berlin")
        assert "01.03.2026 00:30" in (await web_client.get("/buchungen")).text

    async def test_die_fusszeile_nennt_die_zone(
        self, web_client: AsyncClient, session: AsyncSession
    ) -> None:
        """Eine Zeitangabe ohne Zone ist eine Behauptung, die man nicht prüfen kann."""
        await _stelle_zone(session, "Asia/Tokyo")
        assert "Asia/Tokyo" in (await web_client.get("/buchungen")).text

    async def test_die_einstellungen_zeigen_die_auswahl(
        self, web_client: AsyncClient, session: AsyncSession
    ) -> None:
        await _stelle_zone(session, "Asia/Tokyo")
        body = (await web_client.get("/einstellungen")).text
        assert '<option value="Asia/Tokyo" selected>' in body
        assert '<option value="Europe/Berlin" >' in body

    async def test_eine_zone_ausserhalb_der_liste_bleibt_sichtbar(
        self, web_client: AsyncClient, session: AsyncSession
    ) -> None:
        """Dieselbe Bauart wie beim Zahlart-Feld: Fremdes wird vorn angehängt.

        Ohne das stünde die Auswahl auf dem ersten Eintrag der Liste, und das
        erste Speichern überschriebe die eingestellte Zone lautlos.
        """
        await _stelle_zone(session, "Pacific/Chatham")
        body = (await web_client.get("/einstellungen")).text
        assert '<option value="Pacific/Chatham" selected>' in body

    async def test_die_anmeldeseite_kommt_ohne_konto_aus(self, client: AsyncClient) -> None:
        """Dort gibt es noch keine eingestellte Zone — ``Intl`` nimmt die des Browsers."""
        body = (await client.get("/login")).text
        assert body.count("tz: null") == 1
