"""Abos: Nachhol-Lauf, Anteile und das rückwirkende Enddatum.

Der Kern ist die **Idempotenz**. Ein Abo bucht ohne menschliche Bestätigung,
und der Lauf wird nach jedem Seitenaufruf angestoßen — er darf also beliebig
oft und auch gleichzeitig starten, ohne eine zweite Buchung zu erzeugen. Das
hängt an ``UNIQUE (user_id, source, external_id)`` und daran, dass der
Schlüssel den Fälligkeitstag trägt.

Der zweite Schwerpunkt ist das Gegenstück dazu: was passiert, wenn man zu spät
kündigt. Die App darf zurücknehmen, was sie selbst behauptet hat — aber nicht,
woran ein Mensch gearbeitet hat.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.db.session import get_sessionmaker
from app.models.share import MODE_EVEN, ExpenseShare
from app.models.subscription import UNIT_MONTH, UNIT_WEEK
from app.services import subscriptions as service
from tests.conftest import AUTH, OTHER_AUTH, owner_id

# Fest, damit die Erwartungen nicht vom Ausführungstag abhängen. Der 20. liegt
# hinter dem Anker (15.), die Augustfälligkeit ist also bereits gelaufen — das
# ist der Fall, den die Kündigungstests brauchen.
HEUTE = date(2026, 8, 20)


def _payload(**overrides) -> dict:
    payload = {
        "name": "Netflix",
        "amount_cents": -1299,
        "currency": "EUR",
        "category": "Abos",
        "payment_method": "kreditkarte",
        "interval_unit": UNIT_MONTH,
        "interval_count": 1,
        "anchor_day": 15,
        "starts_on": "2026-05-01",
    }
    payload.update(overrides)
    return payload


async def _anlegen(client: AsyncClient, auth: dict = AUTH, **overrides) -> dict:
    response = await client.post("/api/subscriptions", json=_payload(**overrides), headers=auth)
    assert response.status_code == 201, response.text
    return response.json()


async def _nachholen(abo_id: str, today: date = HEUTE) -> list:
    """Der Lauf mit fester „Heute"-Angabe, an der API vorbei.

    Über den Endpunkt liefe er gegen den echten Kalendertag — und ein Test,
    dessen Erwartung vom Ausführungsdatum abhängt, wird irgendwann rot, ohne
    dass sich etwas geändert hat.
    """
    async with get_sessionmaker()() as session:
        sub = await session.get(service.Subscription, uuid.UUID(abo_id))
        assert sub is not None
        return await service.catch_up_one(session, sub, today=today)


async def _buchungen(client: AsyncClient, auth: dict = AUTH) -> list[dict]:
    response = await client.get("/api/expenses?source=subscription&limit=200", headers=auth)
    assert response.status_code == 200, response.text
    return response.json()["items"]


# --------------------------------------------------------------------------
# Der Lauf
# --------------------------------------------------------------------------


class TestNachholen:
    async def test_bucht_die_faelligkeiten_bis_heute(self, client: AsyncClient) -> None:
        abo = await _anlegen(client)
        erzeugt = await _nachholen(abo["id"])

        # 15.05., 15.06., 15.07., 15.08. — der 15.09. liegt hinter HEUTE.
        assert len(erzeugt) == 4
        gebucht = await _buchungen(client)
        # Der Vortag in UTC: lokale Mitternacht ist im Sommer 22:00 des
        # Vortages. Die Auswertung dreht das über AT TIME ZONE zurück.
        assert [b["booked_at"][:10] for b in gebucht] == [
            "2026-08-14",
            "2026-07-14",
            "2026-06-14",
            "2026-05-14",
        ]
        assert {b["amount_cents"] for b in gebucht} == {-1299}
        assert {b["merchant"] for b in gebucht} == {"Netflix"}
        assert {b["category"] for b in gebucht} == {"Abos"}

    async def test_zweiter_lauf_bucht_nichts_nach(self, client: AsyncClient) -> None:
        """Die Eigenschaft, ohne die die Automatik nicht tragbar wäre."""
        abo = await _anlegen(client)
        assert len(await _nachholen(abo["id"])) == 4
        assert await _nachholen(abo["id"]) == []
        assert len(await _buchungen(client)) == 4

    async def test_spaeterer_lauf_holt_nur_das_neue(self, client: AsyncClient) -> None:
        abo = await _anlegen(client)
        await _nachholen(abo["id"], today=date(2026, 6, 30))
        assert len(await _buchungen(client)) == 2

        erzeugt = await _nachholen(abo["id"], today=HEUTE)
        assert len(erzeugt) == 2  # Juli und August
        assert len(await _buchungen(client)) == 4

    async def test_pausiertes_abo_bucht_nicht(self, client: AsyncClient) -> None:
        abo = await _anlegen(client, active=False)
        async with get_sessionmaker()() as session:
            erzeugt = await service.catch_up(session, await owner_id(session), today=HEUTE)
        assert erzeugt == []
        assert await _buchungen(client) == []
        assert abo["active"] is False

    async def test_ends_on_begrenzt_den_lauf(self, client: AsyncClient) -> None:
        abo = await _anlegen(client, ends_on="2026-06-20")
        erzeugt = await _nachholen(abo["id"])
        assert len(erzeugt) == 2  # Mai und Juni

    async def test_woechentlich(self, client: AsyncClient) -> None:
        abo = await _anlegen(
            client,
            interval_unit=UNIT_WEEK,
            interval_count=2,
            anchor_day=None,
            starts_on="2026-07-01",
        )
        erzeugt = await _nachholen(abo["id"])
        assert len(erzeugt) == 4  # 01.07., 15.07., 29.07., 12.08.

    async def test_notbremse_bucht_lieber_nichts(self, client: AsyncClient) -> None:
        """Ein vertipptes Startdatum darf nicht tausende Buchungen erzeugen."""
        abo = await _anlegen(
            client, interval_unit=UNIT_WEEK, anchor_day=None, starts_on="1970-01-01"
        )
        assert await _nachholen(abo["id"]) == []
        assert await _buchungen(client) == []


# --------------------------------------------------------------------------
# Anteile
# --------------------------------------------------------------------------


class TestAnteil:
    async def test_abo_mit_gegenpart_teilt_jede_buchung(self, client: AsyncClient) -> None:
        andere = (await client.get("/api/me", headers=OTHER_AUTH)).json()["public_id"]
        abo = await _anlegen(
            client, share_counterpart_public_id=andere, share_mode=MODE_EVEN
        )
        erzeugt = await _nachholen(abo["id"])
        assert len(erzeugt) == 4

        # Beim Gegenpart steht jede davon als Anteil, mit gedrehtem Vorzeichen.
        offen = (await client.get("/api/shares", headers=OTHER_AUTH)).json()
        assert len(offen) == 4
        # Ausgabe von 12,99 € hälftig: der Besitzer bekommt 6,50 € (der halbe
        # Cent bleibt bei ihm), der Gegenpart schuldet sie.
        assert {s["amount_cents"] for s in offen} == {-650}

    async def test_ohne_gegenpart_entsteht_kein_anteil(self, client: AsyncClient) -> None:
        abo = await _anlegen(client)
        await _nachholen(abo["id"])
        assert (await client.get("/api/shares", headers=OTHER_AUTH)).json() == []

    async def test_gegenpart_muss_es_geben(self, client: AsyncClient) -> None:
        response = await client.post(
            "/api/subscriptions",
            json=_payload(share_counterpart_public_id="ZZZZZ", share_mode=MODE_EVEN),
            headers=AUTH,
        )
        assert response.status_code == 404

    async def test_mit_sich_selbst_teilen_geht_nicht(self, client: AsyncClient) -> None:
        meine = (await client.get("/api/me", headers=AUTH)).json()["public_id"]
        response = await client.post(
            "/api/subscriptions",
            json=_payload(share_counterpart_public_id=meine, share_mode=MODE_EVEN),
            headers=AUTH,
        )
        assert response.status_code == 400

    async def test_modus_ohne_gegenpart_ist_422(self, client: AsyncClient) -> None:
        response = await client.post(
            "/api/subscriptions", json=_payload(share_mode=MODE_EVEN), headers=AUTH
        )
        assert response.status_code == 422


# --------------------------------------------------------------------------
# Vorschau
# --------------------------------------------------------------------------


class TestVorschau:
    async def test_preview_zeigt_die_zahl_vor_dem_speichern(self, client: AsyncClient) -> None:
        response = await client.post(
            "/api/subscriptions/preview", json=_payload(starts_on="2026-01-01"), headers=AUTH
        )
        assert response.status_code == 200
        daten = response.json()
        assert daten["count"] >= 7
        assert daten["first"] == "2026-01-15"
        assert daten["total_cents"] == daten["count"] * -1299

    async def test_preview_speichert_nichts(self, client: AsyncClient) -> None:
        await client.post("/api/subscriptions/preview", json=_payload(), headers=AUTH)
        assert (await client.get("/api/subscriptions", headers=AUTH)).json() == []


# --------------------------------------------------------------------------
# Kündigen, auch rückwirkend
# --------------------------------------------------------------------------


class TestKuendigen:
    async def test_rueckwirkendes_ende_entfernt_die_buchungen_danach(
        self, client: AsyncClient
    ) -> None:
        abo = await _anlegen(client)
        await _nachholen(abo["id"])
        assert len(await _buchungen(client)) == 4

        # Zum 30.06. gekündigt, aber erst im August in der App nachgetragen.
        vorschau = await client.post(
            f"/api/subscriptions/{abo['id']}/end/preview",
            json={"ends_on": "2026-06-30"},
            headers=AUTH,
        )
        assert vorschau.status_code == 200
        assert len(vorschau.json()["removable"]) == 2  # Juli und August
        assert vorschau.json()["removable_cents"] == -2598
        assert len(await _buchungen(client)) == 4, "die Vorschau darf nichts anfassen"

        angewandt = await client.post(
            f"/api/subscriptions/{abo['id']}/end",
            json={"ends_on": "2026-06-30"},
            headers=AUTH,
        )
        assert angewandt.status_code == 200
        assert len(await _buchungen(client)) == 2

    async def test_ende_stoppt_auch_kuenftige_laeufe(self, client: AsyncClient) -> None:
        abo = await _anlegen(client)
        await _nachholen(abo["id"])
        await client.post(
            f"/api/subscriptions/{abo['id']}/end",
            json={"ends_on": "2026-06-30"},
            headers=AUTH,
        )
        assert await _nachholen(abo["id"], today=date(2026, 12, 31)) == []

    async def test_einzelne_buchung_darf_stehenbleiben(self, client: AsyncClient) -> None:
        """Zu spät gekündigt — die Julizahlung ist aber wirklich abgebucht worden."""
        abo = await _anlegen(client)
        await _nachholen(abo["id"])
        vorschau = (
            await client.post(
                f"/api/subscriptions/{abo['id']}/end/preview",
                json={"ends_on": "2026-06-30"},
                headers=AUTH,
            )
        ).json()
        juli = next(p for p in vorschau["removable"] if p["due_on"] == "2026-07-15")

        await client.post(
            f"/api/subscriptions/{abo['id']}/end",
            json={"ends_on": "2026-06-30", "keep_transaction_ids": [juli["transaction_id"]]},
            headers=AUTH,
        )
        übrig = await _buchungen(client)
        assert len(übrig) == 3
        assert juli["transaction_id"] in {b["id"] for b in übrig}

    async def test_ausgeglichener_anteil_blockiert(self, client: AsyncClient) -> None:
        """Es ist echtes Geld geflossen — das nimmt die App nicht zurück."""
        andere = (await client.get("/api/me", headers=OTHER_AUTH)).json()["public_id"]
        abo = await _anlegen(
            client, share_counterpart_public_id=andere, share_mode=MODE_EVEN
        )
        erzeugt = await _nachholen(abo["id"])
        august = max(erzeugt, key=lambda t: t.booked_at)

        async with get_sessionmaker()() as session:
            share = await session.scalar(
                select(ExpenseShare).where(ExpenseShare.transaction_id == august.id)
            )
            assert share is not None
            share_id = share.id
        await client.post(f"/api/shares/{share_id}/settle", headers=OTHER_AUTH)

        vorschau = (
            await client.post(
                f"/api/subscriptions/{abo['id']}/end/preview",
                json={"ends_on": "2026-06-30"},
                headers=AUTH,
            )
        ).json()
        assert [b["due_on"] for b in vorschau["blocked"]] == ["2026-08-15"]
        assert [b["blocked_reason"] for b in vorschau["blocked"]] == [
            service.BLOCK_SETTLED_SHARE
        ]
        assert len(vorschau["removable"]) == 1  # nur der Juli

        await client.post(
            f"/api/subscriptions/{abo['id']}/end",
            json={"ends_on": "2026-06-30"},
            headers=AUTH,
        )
        übrig = {b["booked_at"][:10] for b in await _buchungen(client)}
        assert "2026-08-14" in übrig, "die ausgeglichene Buchung muss stehenbleiben"

    async def test_ende_vor_dem_start_ist_400(self, client: AsyncClient) -> None:
        abo = await _anlegen(client)
        response = await client.post(
            f"/api/subscriptions/{abo['id']}/end",
            json={"ends_on": "2020-01-01"},
            headers=AUTH,
        )
        assert response.status_code == 400


# --------------------------------------------------------------------------
# Verwalten
# --------------------------------------------------------------------------


class TestVerwalten:
    async def test_loeschen_laesst_die_buchungen_stehen(self, client: AsyncClient) -> None:
        """Die Buchungen haben stattgefunden — sie hängen nicht am Fortbestand der Regel."""
        abo = await _anlegen(client)
        await _nachholen(abo["id"])
        assert (
            await client.delete(f"/api/subscriptions/{abo['id']}", headers=AUTH)
        ).status_code == 204
        assert len(await _buchungen(client)) == 4

    async def test_preisaenderung_wirkt_erst_ab_der_naechsten_faelligkeit(
        self, client: AsyncClient
    ) -> None:
        abo = await _anlegen(client)
        await _nachholen(abo["id"], today=date(2026, 6, 30))

        await client.put(
            f"/api/subscriptions/{abo['id']}",
            json=_payload(amount_cents=-1499),
            headers=AUTH,
        )
        await _nachholen(abo["id"], today=HEUTE)

        beträge = sorted(b["amount_cents"] for b in await _buchungen(client))
        assert beträge == [-1499, -1499, -1299, -1299]

    async def test_liste_zeigt_naechsten_termin_und_offene(self, client: AsyncClient) -> None:
        abo = await _anlegen(client)
        liste = (await client.get("/api/subscriptions", headers=AUTH)).json()
        assert len(liste) == 1
        assert liste[0]["id"] == abo["id"]
        # Der Lauf ist hier absichtlich nicht gelaufen, es steht also alles
        # seit Mai offen. Die genaue Zahl hängt am echten Kalendertag und wird
        # deshalb eine Ebene tiefer festgenagelt, wo „heute" vorgebbar ist.
        assert liste[0]["open_count"] >= 3
        assert liste[0]["next_due"] is not None

    async def test_open_counts_zaehlt_genau(self, client: AsyncClient) -> None:
        await _anlegen(client)
        async with get_sessionmaker()() as session:
            uid = await owner_id(session)
            subs = await service.list_for_user(session, uid)
            zahlen = await service.open_counts(session, uid, subs, today=HEUTE)
        assert zahlen[subs[0].id] == 4

    async def test_offene_gehen_nach_dem_lauf_auf_null(self, client: AsyncClient) -> None:
        await _anlegen(client)
        # Bewusst mit dem **echten** Kalendertag, damit die Zahl danach
        # unabhängig vom Ausführungsdatum null ist.
        async with get_sessionmaker()() as session:
            await service.catch_up(session, await owner_id(session))
        liste = (await client.get("/api/subscriptions", headers=AUTH)).json()
        assert liste[0]["open_count"] == 0

    @pytest.mark.parametrize(
        ("feld", "wert"),
        [
            ("amount_cents", 0),
            ("interval_unit", "fortnight"),
            ("interval_count", 0),
            ("anchor_day", 32),
            ("anchor_month", 13),
            ("share_mode", "irgendwas"),
        ],
    )
    async def test_unsinnige_angaben_sind_422(
        self, client: AsyncClient, feld: str, wert: object
    ) -> None:
        response = await client.post(
            "/api/subscriptions", json=_payload(**{feld: wert}), headers=AUTH
        )
        assert response.status_code == 422

    async def test_ende_vor_start_beim_anlegen_ist_422(self, client: AsyncClient) -> None:
        response = await client.post(
            "/api/subscriptions",
            json=_payload(starts_on="2026-05-01", ends_on="2026-04-01"),
            headers=AUTH,
        )
        assert response.status_code == 422


# --------------------------------------------------------------------------
# Der Auslöser
# --------------------------------------------------------------------------


class TestAusloeser:
    async def test_seitenaufruf_holt_nach(self, client: AsyncClient, web_client) -> None:
        """Es gibt keinen Scheduler — die Seite selbst stößt den Lauf an.

        ``web_client`` ist derselbe Client mit gesetztem Sitzungscookie. Der
        Lauf hängt an der Session-Dependency und damit an **jeder** HTML-Seite,
        nicht an einer bestimmten.
        """
        await _anlegen(client)
        assert await _buchungen(client) == []

        assert (await web_client.get("/buchungen")).status_code == 200

        # Startdatum 01.05. mit Anker am 15.: bis heute sind das mindestens
        # Mai, Juni und Juli. Die genaue Zahl hängt am Kalendertag.
        assert len(await _buchungen(client)) >= 3

    async def test_seitenaufruf_bucht_nicht_doppelt(
        self, client: AsyncClient, web_client
    ) -> None:
        await _anlegen(client)
        await web_client.get("/buchungen")
        nach_dem_ersten = len(await _buchungen(client))
        assert nach_dem_ersten >= 3

        for _ in range(3):
            await web_client.get("/")
        assert len(await _buchungen(client)) == nach_dem_ersten


# --------------------------------------------------------------------------
# Die Seite
# --------------------------------------------------------------------------


class TestSeite:
    async def test_gitter_zeigt_das_abo(self, client: AsyncClient, web_client) -> None:
        await _anlegen(client)
        body = (await web_client.get("/abos")).text
        assert "Netflix" in body
        assert "monatlich" in body
        # Buchstabenkachel mit stabilem Farbton statt eines geladenen Logos.
        assert f'--h: {service.icon_hue("Netflix")}' in body

    async def test_fixkosten_stehen_oben(self, client: AsyncClient, web_client) -> None:
        await _anlegen(client, amount_cents=-1299)
        await _anlegen(client, name="Spotify", amount_cents=-1099)
        body = (await web_client.get("/abos")).text
        assert "Fixkosten pro Monat" in body
        assert "23,98" in body  # 12,99 + 10,99

    async def test_jahresabo_zeigt_den_monatswert_dazu(
        self, client: AsyncClient, web_client
    ) -> None:
        await _anlegen(
            client, name="Domain", amount_cents=-1200, interval_unit="year", anchor_day=None
        )
        body = (await web_client.get("/abos")).text
        assert "jährlich" in body
        assert "1,00" in body, "der Monatswert gehört daneben, sonst ist er nicht vergleichbar"

    async def test_monatsabo_zeigt_den_wert_nicht_doppelt(
        self, client: AsyncClient, web_client
    ) -> None:
        await _anlegen(client, amount_cents=-1000)
        body = (await web_client.get("/abos")).text
        assert body.count("≈") == 0

    async def test_pausiertes_abo_ist_markiert(self, client: AsyncClient, web_client) -> None:
        await _anlegen(client, active=False)
        assert "pausiert" in (await web_client.get("/abos")).text

    async def test_geteiltes_abo_nennt_den_gegenpart(
        self, client: AsyncClient, web_client
    ) -> None:
        andere = (await client.get("/api/me", headers=OTHER_AUTH)).json()
        await _anlegen(
            client, share_counterpart_public_id=andere["public_id"], share_mode=MODE_EVEN
        )
        assert "geteilt mit" in (await web_client.get("/abos")).text

    async def test_offene_faelligkeiten_stehen_an_der_karte(
        self, client: AsyncClient, web_client
    ) -> None:
        """Der Nachhol-Lauf ist ein BackgroundTask **nach** der Antwort.

        Beim allerersten Aufruf steht die Zahl deshalb noch da; beim zweiten
        ist sie weg. Genau diese Reihenfolge prüft der Test.
        """
        await _anlegen(client)
        assert "offene Fälligkeit" in (await web_client.get("/abos")).text
        assert "offene Fälligkeit" not in (await web_client.get("/abos")).text

    async def test_zahlarten_sind_dieselben_wie_beim_erfassen(self, web_client) -> None:
        """Beide Formulare binden ``_zahlarten.html`` ein — hier steht, warum.

        Eine zweite Kopie der Liste fällt niemandem auf: sie sieht auf jeder
        Seite für sich richtig aus, und dass eine Zahlart nur in einem der
        beiden Formulare steht, merkt man erst, wenn man sie dort sucht.
        """
        import re

        def zahlarten(html: str, select_id: str) -> list[str]:
            block = re.search(
                rf'<select id="{select_id}"[^>]*>(.*?)</select>', html, re.S
            )
            assert block, f"kein <select id={select_id}> gefunden"
            return re.findall(r'<option value="([^"]+)"', block.group(1))

        abos = zahlarten((await web_client.get("/abos")).text, "f-payment")
        neu = zahlarten((await web_client.get("/neu")).text, "payment_method")

        assert abos == neu
        assert "direct_debit" in abos, "das ist die Zahlart, die ein Abo meistens hat"

    async def test_leere_seite_sagt_es(self, web_client) -> None:
        body = (await web_client.get("/abos")).text
        assert "Noch kein Abo angelegt" in body

    async def test_navigation_verlinkt_die_seite(self, web_client) -> None:
        assert 'href="/abos"' in (await web_client.get("/buchungen")).text

    async def test_seite_braucht_eine_sitzung(self, client: AsyncClient) -> None:
        response = await client.get("/abos", follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"].startswith("/login?next=")


# --------------------------------------------------------------------------
# Datentrennung
# --------------------------------------------------------------------------


class TestTrennung:
    async def test_fremdes_abo_ist_404(self, client: AsyncClient) -> None:
        abo = await _anlegen(client)
        for methode, pfad in [
            ("get", f"/api/subscriptions/{abo['id']}"),
            ("delete", f"/api/subscriptions/{abo['id']}"),
        ]:
            response = await getattr(client, methode)(pfad, headers=OTHER_AUTH)
            assert response.status_code == 404, f"{methode} {pfad}"

    async def test_fremdes_abo_laesst_sich_nicht_beenden(self, client: AsyncClient) -> None:
        abo = await _anlegen(client)
        response = await client.post(
            f"/api/subscriptions/{abo['id']}/end",
            json={"ends_on": "2026-06-30"},
            headers=OTHER_AUTH,
        )
        assert response.status_code == 404

    async def test_liste_zeigt_nur_eigene(self, client: AsyncClient) -> None:
        await _anlegen(client)
        assert (await client.get("/api/subscriptions", headers=OTHER_AUTH)).json() == []

    async def test_lauf_bucht_nur_beim_eigentuemer(self, client: AsyncClient) -> None:
        abo = await _anlegen(client)
        await _nachholen(abo["id"])
        assert await _buchungen(client, OTHER_AUTH) == []
