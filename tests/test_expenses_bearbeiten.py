"""Buchungen korrigieren und löschen — und vor allem: wann nicht.

Der Änderungsweg ist die eine Stelle, an der ein abgeschlossener Datensatz
doch noch angefasst wird. Tragbar ist er wegen der Bremsen, und deshalb prüft
dieses Modul jede einzelne davon:

* ein **ausgeglichener** Anteil sperrt alles — dort ist Geld geflossen;
* ein **offener** Anteil sperrt Betrag und Währung, weil der Anteil als Zahl
  gespeichert ist und nicht mitwandert;
* **Elemente** sperren Betrag und Währung, sonst bliebe die Summenklammer
  zurück;
* eine **Abo-Buchung** lässt sich nicht löschen, weil der Nachhol-Lauf sie
  wiederbrächte.

Die letzte ist die unauffälligste und der Grund, warum sie hier zweimal
vorkommt: einmal als 409 und einmal als Nachweis, dass ein Lauf danach nichts
anderes tut.
"""

from __future__ import annotations

import uuid
from datetime import date

import pytest
from httpx import AsyncClient

from app.db.session import get_sessionmaker
from app.models.attachment import OCR_DONE, OCR_NEEDS_REVIEW, Attachment
from app.models.share import MODE_EVEN
from app.models.transaction import SOURCE_SUBSCRIPTION, Transaction
from app.services import receipts as receipt_service
from app.services import subscriptions as subscription_service
from tests.conftest import AUTH, OTHER_AUTH, owner_id

# Ein minimales, aber echtes PNG (1×1 px) — dieselbe Vorlage wie in
# tests/test_receipts.py.
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
    "890000000a49444154789c6360000002000100ffff03000006000557bfabd400"
    "00000049454e44ae426082"
)


def _payload(**overrides) -> dict:
    return {
        "merchant": "Rewe",
        "amount_cents": -2000,
        "currency": "EUR",
        "payment_method": "girocard",
        "category": "Lebensmittel",
        **overrides,
    }


async def _buchung(client: AsyncClient, auth: dict = AUTH, **overrides) -> dict:
    response = await client.post(
        "/api/expenses", json=_payload(**overrides), headers=auth
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _teilen(client: AsyncClient, transaction_id: str) -> dict:
    andere = (await client.get("/api/me", headers=OTHER_AUTH)).json()["public_id"]
    response = await client.post(
        f"/api/expenses/{transaction_id}/share",
        json={"counterpart_public_id": andere, "mode": MODE_EVEN},
        headers=AUTH,
    )
    assert response.status_code == 201, response.text
    return response.json()


# --------------------------------------------------------------------------- #
# Korrigieren
# --------------------------------------------------------------------------- #


class TestKorrigieren:
    async def test_aendert_nur_was_mitgeschickt_wurde(self, client: AsyncClient) -> None:
        """Weggelassen heißt unverändert — das ist der ganze Sinn von PATCH."""
        tx = await _buchung(client, note="ursprünglich")

        response = await client.patch(
            f"/api/expenses/{tx['id']}", json={"merchant": "REWE Markt"}, headers=AUTH
        )
        assert response.status_code == 200, response.text
        geaendert = response.json()

        assert geaendert["merchant"] == "REWE Markt"
        assert geaendert["note"] == "ursprünglich"
        assert geaendert["category"] == "Lebensmittel"
        assert geaendert["amount_cents"] == -2000

    async def test_kategorie_und_notiz_lassen_sich_leeren(self, client: AsyncClient) -> None:
        """``null`` ist hier eine Ansage und kein vergessenes Feld."""
        tx = await _buchung(client, note="weg damit")

        response = await client.patch(
            f"/api/expenses/{tx['id']}",
            json={"category": None, "note": None},
            headers=AUTH,
        )
        assert response.status_code == 200, response.text
        assert response.json()["category"] is None
        assert response.json()["note"] is None

    async def test_haendler_laesst_sich_nicht_leeren(self, client: AsyncClient) -> None:
        """Änderbar ja, leerbar nein.

        Ohne diese Grenze wäre „Feld weggelassen" von „Feld auf null" nicht zu
        unterscheiden, und eine Korrektur an der Notiz löschte den Händler mit.
        """
        tx = await _buchung(client)

        response = await client.patch(
            f"/api/expenses/{tx['id']}", json={"merchant": None}, headers=AUTH
        )
        assert response.status_code == 422

    async def test_betrag_aendert_sich_ohne_elemente_und_anteil(
        self, client: AsyncClient
    ) -> None:
        tx = await _buchung(client)

        response = await client.patch(
            f"/api/expenses/{tx['id']}", json={"amount_cents": -2500}, headers=AUTH
        )
        assert response.status_code == 200, response.text
        assert response.json()["amount_cents"] == -2500

    @pytest.mark.parametrize("feld", ["source", "external_id", "status", "user_id"])
    async def test_rahmen_laesst_sich_nicht_verschieben(
        self, client: AsyncClient, feld: str
    ) -> None:
        """Herkunft, Status und Eigentümer stehen nicht im Schema.

        Der Eigentümer ist der wichtigste davon: ``expense_shares.owner_id``
        spiegelt ihn, und die Salden laufen über diese Spalte statt über einen
        Join. Ein Änderungsweg, der ihn verschöbe, ließe beide auseinanderlaufen.
        """
        tx = await _buchung(client)

        response = await client.patch(
            f"/api/expenses/{tx['id']}", json={feld: "irgendwas"}, headers=AUTH
        )
        assert response.status_code == 422


# --------------------------------------------------------------------------- #
# Die Bremsen
# --------------------------------------------------------------------------- #


class TestBremsen:
    async def test_elemente_frieren_den_betrag_ein(self, client: AsyncClient) -> None:
        """Sonst bliebe ``sum(line_items) == amount_cents`` zurück."""
        tx = await _buchung(
            client,
            amount_cents=-2000,
            line_items=[
                {"name": "Käse", "total_cents": -1200},
                {"name": "Brot", "total_cents": -800},
            ],
        )

        response = await client.patch(
            f"/api/expenses/{tx['id']}", json={"amount_cents": -2500}, headers=AUTH
        )
        assert response.status_code == 409

        # Die Beschriftung geht trotzdem: gesperrt ist der Betrag, nicht die Zeile.
        response = await client.patch(
            f"/api/expenses/{tx['id']}", json={"category": "Haushalt"}, headers=AUTH
        )
        assert response.status_code == 200, response.text
        assert response.json()["category"] == "Haushalt"

    async def test_offener_anteil_friert_den_betrag_ein(self, client: AsyncClient) -> None:
        """Der Anteil ist eine gespeicherte Zahl und wanderte nicht mit."""
        tx = await _buchung(client)
        await _teilen(client, tx["id"])

        response = await client.patch(
            f"/api/expenses/{tx['id']}", json={"amount_cents": -3000}, headers=AUTH
        )
        assert response.status_code == 409

        response = await client.patch(
            f"/api/expenses/{tx['id']}", json={"note": "Einkauf für beide"}, headers=AUTH
        )
        assert response.status_code == 200, response.text

    async def test_ausgeglichener_anteil_sperrt_alles(self, client: AsyncClient) -> None:
        """Ab hier ist echtes Geld geflossen — dieselbe Grenze wie beim Abo-Ende."""
        tx = await _buchung(client)
        share = await _teilen(client, tx["id"])

        response = await client.post(f"/api/shares/{share['id']}/settle", headers=AUTH)
        assert response.status_code == 200, response.text

        for body in ({"note": "doch nicht"}, {"amount_cents": -1}, {"merchant": "X"}):
            response = await client.patch(
                f"/api/expenses/{tx['id']}", json=body, headers=AUTH
            )
            assert response.status_code == 409, body

        response = await client.delete(f"/api/expenses/{tx['id']}", headers=AUTH)
        assert response.status_code == 409

    async def test_gegenpart_kann_nichts_aendern(self, client: AsyncClient) -> None:
        """Die übernommene Zeile ist eine Ableitung, kein zweiter Datensatz.

        Für den Gegenpart ist die fremde Buchung 404 — nicht 403, sonst wäre
        die Antwort eine Bestätigung, dass es sie gibt.
        """
        tx = await _buchung(client)
        await _teilen(client, tx["id"])

        for methode in ("patch", "delete"):
            call = getattr(client, methode)
            kwargs = {"json": {"note": "meins"}} if methode == "patch" else {}
            response = await call(
                f"/api/expenses/{tx['id']}", headers=OTHER_AUTH, **kwargs
            )
            assert response.status_code == 404


# --------------------------------------------------------------------------- #
# Löschen
# --------------------------------------------------------------------------- #


class TestLoeschen:
    async def test_vorschau_zaehlt_auf_und_aendert_nichts(self, client: AsyncClient) -> None:
        tx = await _buchung(
            client,
            line_items=[
                {"name": "Käse", "total_cents": -1200},
                {"name": "Brot", "total_cents": -800},
            ],
        )
        await _teilen(client, tx["id"])

        response = await client.post(
            f"/api/expenses/{tx['id']}/delete/preview", headers=AUTH
        )
        assert response.status_code == 200, response.text
        plan = response.json()

        assert plan["blocked"] is None
        assert plan["item_count"] == 2
        assert plan["share_labels"] == ["andere"]
        assert plan["receipt_count"] == 0
        assert plan["amount_cents"] == -2000

        # „ändert nichts" ist die halbe Zusage der Vorschau: Buchung, Elemente
        # und Anteil stehen danach unverändert da.
        liste = (await client.get("/api/expenses", headers=AUTH)).json()
        assert liste["total"] == 1
        assert len(liste["items"][0]["line_items"]) == 2
        assert len((await client.get("/api/shares", headers=OTHER_AUTH)).json()) == 1

    async def test_loescht_buchung_elemente_und_anteil(self, client: AsyncClient) -> None:
        """Beim Gegenpart verschwindet die Zeile ersatzlos — wie beim Zurücknehmen."""
        tx = await _buchung(client, line_items=[{"name": "Käse", "total_cents": -2000}])
        await _teilen(client, tx["id"])

        assert len((await client.get("/api/shares", headers=OTHER_AUTH)).json()) == 1

        response = await client.delete(f"/api/expenses/{tx['id']}", headers=AUTH)
        assert response.status_code == 204, response.text

        assert (await client.get("/api/expenses", headers=AUTH)).json()["total"] == 0
        assert (await client.get("/api/shares", headers=OTHER_AUTH)).json() == []

        async with get_sessionmaker()() as session:
            uebrig = await session.get(Transaction, uuid.UUID(tx["id"]))
            assert uebrig is None

    async def test_beleg_kehrt_ungebucht_nach_pruefen_zurueck(
        self, client: AsyncClient
    ) -> None:
        """Der Beleg geht **nicht** mit: ``ocr_raw`` und ``sha256`` sind dauerhaft.

        Sein Status geht dabei auf ``needs_review`` zurück. Ohne diesen
        Rückschritt wäre er ungebucht und trotzdem zum Wegräumen freigegeben —
        löschbar ist in der Retention ausschließlich ``done``.
        """
        upload = await client.post(
            "/api/receipts", files={"file": ("bon.png", PNG, "image/png")}, headers=AUTH
        )
        assert upload.status_code == 202, upload.text
        attachment_id = upload.json()["attachments"][0]["id"]

        gebucht = await client.post(
            f"/api/receipts/{attachment_id}/booking",
            json=_payload(line_items=[{"name": "Käse", "total_cents": -2000}]),
            headers=AUTH,
        )
        assert gebucht.status_code in (200, 201), gebucht.text
        transaction_id = gebucht.json()["id"]

        async with get_sessionmaker()() as session:
            attachment = await session.get(Attachment, uuid.UUID(attachment_id))
            assert attachment is not None
            assert attachment.ocr_status == OCR_DONE

        vorschau = (
            await client.post(f"/api/expenses/{transaction_id}/delete/preview", headers=AUTH)
        ).json()
        assert vorschau["receipt_count"] == 1
        assert vorschau["receipt_images"] == 1

        response = await client.delete(f"/api/expenses/{transaction_id}", headers=AUTH)
        assert response.status_code == 204, response.text

        async with get_sessionmaker()() as session:
            attachment = await session.get(Attachment, uuid.UUID(attachment_id))
            assert attachment is not None, "der Beleg selbst bleibt"
            assert attachment.transaction_id is None
            assert attachment.ocr_status == OCR_NEEDS_REVIEW

            # Und er steht wieder in der Liste, die /pruefen zeigt.
            offen = await receipt_service.unbooked(session, await owner_id(session))
            assert [str(a.id) for a in offen] == [attachment_id]

    async def test_fremde_buchung_ist_404(self, client: AsyncClient) -> None:
        tx = await _buchung(client, auth=OTHER_AUTH)

        for aufruf in (
            client.delete(f"/api/expenses/{tx['id']}", headers=AUTH),
            client.post(f"/api/expenses/{tx['id']}/delete/preview", headers=AUTH),
        ):
            assert (await aufruf).status_code == 404


# --------------------------------------------------------------------------- #
# Abo-Buchungen
# --------------------------------------------------------------------------- #


class TestAboBuchungen:
    """Die unauffälligste Bremse: löschen wäre hier schlicht wirkungslos.

    Offene Fälligkeiten sind die Differenz aus ``due_dates()`` und den
    vorhandenen ``external_id``-Werten. Eine gelöschte Zeile ist damit wieder
    offen — der nächste Seitenaufruf bucht sie neu, und wer sie loswerden will,
    hat nichts gewonnen. Der Weg dafür ist ``ends_on`` am Abo.
    """

    async def _abo_mit_buchung(self, client: AsyncClient) -> str:
        response = await client.post(
            "/api/subscriptions",
            json={
                "name": "Netflix",
                "amount_cents": -1299,
                "currency": "EUR",
                "payment_method": "Kreditkarte",
                "interval_unit": "month",
                "interval_count": 1,
                "anchor_day": 15,
                "starts_on": "2026-05-01",
            },
            headers=AUTH,
        )
        assert response.status_code == 201, response.text

        async with get_sessionmaker()() as session:
            sub = await session.get(
                subscription_service.Subscription, uuid.UUID(response.json()["id"])
            )
            assert sub is not None
            await subscription_service.catch_up_one(session, sub, today=date(2026, 6, 20))

        gebucht = (
            await client.get("/api/expenses", params={"source": "subscription"}, headers=AUTH)
        ).json()
        assert gebucht["total"] >= 1
        return gebucht["items"][0]["id"]

    async def test_nicht_loeschbar(self, client: AsyncClient) -> None:
        transaction_id = await self._abo_mit_buchung(client)

        vorschau = (
            await client.post(f"/api/expenses/{transaction_id}/delete/preview", headers=AUTH)
        ).json()
        assert vorschau["blocked"] == "subscription"

        response = await client.delete(f"/api/expenses/{transaction_id}", headers=AUTH)
        assert response.status_code == 409
        assert "Abo" in response.json()["detail"] or "Enddatum" in response.json()["detail"]

    async def test_beschriftung_bleibt_aenderbar(self, client: AsyncClient) -> None:
        """Gesperrt ist das Löschen, nicht die Korrektur eines Tippfehlers."""
        transaction_id = await self._abo_mit_buchung(client)

        response = await client.patch(
            f"/api/expenses/{transaction_id}",
            json={"category": "Unterhaltung"},
            headers=AUTH,
        )
        assert response.status_code == 200, response.text
        assert response.json()["category"] == "Unterhaltung"
        assert response.json()["source"] == SOURCE_SUBSCRIPTION


# --------------------------------------------------------------------------- #
# Die Seite
# --------------------------------------------------------------------------- #


async def test_buchungsliste_rendert_die_sperren(web_client: AsyncClient) -> None:
    """Die Sperren kommen serverseitig ins Markup, nicht aus einer JS-Kopie."""
    frei = await _buchung(web_client, merchant="Frei")
    mit_elementen = await _buchung(
        web_client,
        merchant="MitElementen",
        line_items=[{"name": "Käse", "total_cents": -2000}],
    )

    seite = await web_client.get("/buchungen")
    assert seite.status_code == 200, seite.text
    html = seite.text

    assert 'id="bearbeiten"' in html, "der Dialog wird eingebunden"
    assert f'data-edit="{frei["id"]}"' in html
    assert f'data-edit="{mit_elementen["id"]}"' in html
    # Die Zeile mit Elementen trägt ihre Betragssperre als Grund im Markup.
    assert 'data-amount-block="line_items"' in html
    # Die freie Zeile hat keinen Grund — und damit ein leeres Attribut.
    assert 'data-amount-block=""' in html
