"""Beleg → Buchung: Summenprüfung, Idempotenz über den sha256, Statuswechsel."""

from __future__ import annotations

import io

import pytest
from sqlalchemy import func, select

from app.models.attachment import OCR_DONE, OCR_SKIPPED, Attachment
from app.models.transaction import SOURCE_RECEIPT, Transaction
from tests.conftest import AUTH


def _image(content: bytes = b"beleg-bytes") -> dict:
    return {"file": ("bon.jpg", io.BytesIO(content), "image/jpeg")}


async def _upload(client, content: bytes = b"beleg-bytes") -> dict:
    res = await client.post("/api/receipts", files=_image(content), headers=AUTH)
    assert res.status_code == 202
    return res.json()["attachments"][0]


def _payload(**overrides) -> dict:
    payload = {
        "merchant": "REWE",
        "amount_cents": -7840,
        "payment_method": "girocard",
        "line_items": [],
    }
    payload.update(overrides)
    return payload


class TestBooking:
    async def test_bucht_beleg_und_verknuepft(self, client, session) -> None:
        attachment = await _upload(client)

        res = await client.post(
            f"/api/receipts/{attachment['id']}/booking", json=_payload(), headers=AUTH
        )

        assert res.status_code == 201
        body = res.json()
        assert body["amount_cents"] == -7840
        assert body["source"] == SOURCE_RECEIPT
        # Der sha256 des Bildes ist die external_id — die Deduplizierungsklammer.
        assert body["external_id"] == attachment["sha256"]
        assert body["status"] == "confirmed"

        stored = await session.scalar(
            select(Attachment).where(Attachment.id == attachment["id"])
        )
        assert str(stored.transaction_id) == body["id"]
        # 'done' heißt in dieser App "von einem Menschen geprüft".
        assert stored.ocr_status == OCR_DONE

    async def test_positionen_werden_uebernommen(self, client) -> None:
        attachment = await _upload(client)

        res = await client.post(
            f"/api/receipts/{attachment['id']}/booking",
            json=_payload(
                amount_cents=-499,
                line_items=[
                    {"name": "BADEJUNGE SCH.", "category": "Käse", "total_cents": -249},
                    {"name": "MÜSLI", "category": "Cerealien", "total_cents": -250},
                ],
            ),
            headers=AUTH,
        )

        assert res.status_code == 201
        items = res.json()["line_items"]
        assert [i["name"] for i in items] == ["BADEJUNGE SCH.", "MÜSLI"]
        # Rohtext bleibt Rohtext, die Kategorie ist die Kopie aus dem Wörterbuch.
        assert [i["category"] for i in items] == ["Käse", "Cerealien"]
        assert [i["position"] for i in items] == [0, 1]

    async def test_pfandrueckgabe_darf_positiv_sein(self, client) -> None:
        """Auf dem Bon steht kein Vorzeichen — Leergut bringt Geld zurück."""
        attachment = await _upload(client)

        res = await client.post(
            f"/api/receipts/{attachment['id']}/booking",
            json=_payload(
                amount_cents=-175,
                line_items=[
                    {"name": "MILCH", "total_cents": -200},
                    {"name": "PFANDRUECKGABE", "total_cents": 25},
                ],
            ),
            headers=AUTH,
        )

        assert res.status_code == 201
        assert sum(i["total_cents"] for i in res.json()["line_items"]) == -175

    async def test_summe_muss_aufgehen(self, client, session) -> None:
        """Die Prüfung, die diese Daten überhaupt vertrauenswürdig macht."""
        attachment = await _upload(client)

        res = await client.post(
            f"/api/receipts/{attachment['id']}/booking",
            json=_payload(
                amount_cents=-7840,
                line_items=[{"name": "MILCH", "total_cents": -200}],
            ),
            headers=AUTH,
        )

        assert res.status_code == 422
        assert "Differenz" in res.json()["detail"]

        # Nichts angelegt, nichts verändert.
        assert await session.scalar(select(func.count()).select_from(Transaction)) == 0
        stored = await session.scalar(
            select(Attachment).where(Attachment.id == attachment["id"])
        )
        assert stored.transaction_id is None
        # Unverändert der Stand nach dem Upload — die NoopOCR läuft in den
        # Tests tatsächlich mit und setzt 'skipped'.
        assert stored.ocr_status == OCR_SKIPPED

    async def test_ohne_positionen_keine_summenpruefung(self, client) -> None:
        """Nur den Gesamtbetrag erfassen muss erlaubt bleiben."""
        attachment = await _upload(client)

        res = await client.post(
            f"/api/receipts/{attachment['id']}/booking", json=_payload(), headers=AUTH
        )

        assert res.status_code == 201
        assert res.json()["line_items"] == []

    async def test_summe_aus_menge_mal_einzelpreis(self, client) -> None:
        attachment = await _upload(client)

        res = await client.post(
            f"/api/receipts/{attachment['id']}/booking",
            json=_payload(
                amount_cents=-150,
                line_items=[{"name": "TOMATEN", "qty": "0.375", "unit_price_cents": -400}],
            ),
            headers=AUTH,
        )

        # 0.375 × 400 = 150, kaufmännisch gerundet. Gegen die Belegsumme geprüft
        # wird der berechnete Wert, nicht der fehlende.
        assert res.status_code == 201
        assert res.json()["line_items"][0]["total_cents"] == -150

    async def test_zweites_absenden_bucht_nicht_erneut(self, client, session) -> None:
        attachment = await _upload(client)
        url = f"/api/receipts/{attachment['id']}/booking"

        first = await client.post(url, json=_payload(), headers=AUTH)
        second = await client.post(url, json=_payload(amount_cents=-9999), headers=AUTH)

        assert first.status_code == 201
        assert second.status_code == 200
        # Der zweite Aufruf ändert nichts, auch nicht den abweichenden Betrag.
        assert second.json()["id"] == first.json()["id"]
        assert second.json()["amount_cents"] == -7840
        assert await session.scalar(select(func.count()).select_from(Transaction)) == 1

    async def test_unbekannter_beleg_ist_404(self, client) -> None:
        res = await client.post(
            "/api/receipts/00000000-0000-0000-0000-000000000000/booking",
            json=_payload(),
            headers=AUTH,
        )
        assert res.status_code == 404

    async def test_ohne_token_abgelehnt(self, client) -> None:
        attachment = await _upload(client)
        res = await client.post(f"/api/receipts/{attachment['id']}/booking", json=_payload())
        assert res.status_code == 401


class TestReceiptImage:
    async def test_liefert_das_bild(self, client) -> None:
        attachment = await _upload(client, b"\xff\xd8\xff-jpeg-ish")

        res = await client.get(f"/api/receipts/{attachment['id']}/image", headers=AUTH)

        assert res.status_code == 200
        assert res.headers["content-type"].startswith("image/jpeg")
        assert res.content == b"\xff\xd8\xff-jpeg-ish"

    async def test_ohne_token_abgelehnt(self, client) -> None:
        """Belegfotos sind kein offener Inhalt — bei BIND_ADDR=0.0.0.0 hinge sonst
        das ganze LAN daran."""
        attachment = await _upload(client)

        res = await client.get(f"/api/receipts/{attachment['id']}/image")

        assert res.status_code == 401

    async def test_geraeumtes_bild_ist_404(self, client, session) -> None:
        attachment = await _upload(client)
        stored = await session.scalar(
            select(Attachment).where(Attachment.id == attachment["id"])
        )
        stored.file_path = None
        await session.commit()

        res = await client.get(f"/api/receipts/{attachment['id']}/image", headers=AUTH)

        assert res.status_code == 404
        assert "geräumt" in res.json()["detail"]

    async def test_unbekannter_beleg_ist_404(self, client) -> None:
        res = await client.get(
            "/api/receipts/00000000-0000-0000-0000-000000000000/image", headers=AUTH
        )
        assert res.status_code == 404


class TestPruefenSeiten:
    async def test_warteschlange_zeigt_ungebuchte(self, web_client) -> None:
        attachment = await _upload(web_client)

        res = await web_client.get("/pruefen")

        assert res.status_code == 200
        assert attachment["sha256"][:12] in res.text

    async def test_gebuchter_beleg_verlaesst_die_warteschlange(self, web_client) -> None:
        attachment = await _upload(web_client)
        await web_client.post(
            f"/api/receipts/{attachment['id']}/booking", json=_payload(), headers=AUTH
        )

        res = await web_client.get("/pruefen")

        assert attachment["sha256"][:12] not in res.text

    async def test_detailseite_braucht_eine_sitzung(self, web_client) -> None:
        """Mit Sitzung erreichbar — und der Token bleibt trotzdem draußen."""
        attachment = await _upload(web_client)

        res = await web_client.get(f"/pruefen/{attachment['id']}")

        assert res.status_code == 200
        assert attachment["id"] in res.text
        # Der Server backt den Token nirgends ins HTML.
        assert AUTH["Authorization"].removeprefix("Bearer ") not in res.text

        # Ohne Cookie dieselbe Seite: Umleitung auf die Anmeldung.
        web_client.cookies.clear()
        ohne = await web_client.get(f"/pruefen/{attachment['id']}", follow_redirects=False)
        assert ohne.status_code == 303

    async def test_detailseite_zeigt_bestehende_buchung(self, web_client) -> None:
        attachment = await _upload(web_client)
        await web_client.post(
            f"/api/receipts/{attachment['id']}/booking", json=_payload(), headers=AUTH
        )

        res = await web_client.get(f"/pruefen/{attachment['id']}")

        assert "bereits gebucht" in res.text

    async def test_unbekannter_beleg_ist_404(self, web_client) -> None:
        res = await web_client.get("/pruefen/00000000-0000-0000-0000-000000000000")
        assert res.status_code == 404


class TestAliasApi:
    async def test_anlegen_und_nachschlagen(self, client) -> None:
        created = await client.post(
            "/api/aliases", json={"raw_name": "BADEJUNGE SCH.", "category": "Käse"}, headers=AUTH
        )
        assert created.status_code == 201
        # Normalisiert abgelegt, damit es wiedergefunden wird.
        assert created.json()["raw_name"] == "BADEJUNGE SCH"

        found = await client.get("/api/aliases/lookup?name=badejunge%20sch", headers=AUTH)

        assert found.status_code == 200
        result = found.json()["results"]["BADEJUNGE SCH"]
        assert result["exact"]["category"] == "Käse"
        assert result["suggestions"] == []

    async def test_verleser_kommt_als_vorschlag(self, client) -> None:
        await client.post(
            "/api/aliases", json={"raw_name": "BADEJUNGE SCH.", "category": "Käse"}, headers=AUTH
        )

        found = await client.get("/api/aliases/lookup?name=BADEJUNCE+SCH", headers=AUTH)

        result = found.json()["results"]["BADEJUNCE SCH"]
        assert result["exact"] is None
        assert result["suggestions"][0]["alias"]["category"] == "Käse"
        assert result["suggestions"][0]["score"] > 0.45

    async def test_mehrere_namen_in_einer_abfrage(self, client) -> None:
        for raw, cat in [("MÜSLI", "Cerealien"), ("MILCH", "Molkerei")]:
            await client.post("/api/aliases", json={"raw_name": raw, "category": cat}, headers=AUTH)

        found = await client.get("/api/aliases/lookup?name=MUESLI&name=MILCH", headers=AUTH)

        results = found.json()["results"]
        assert results["MUESLI"]["exact"]["category"] == "Cerealien"
        assert results["MILCH"]["exact"]["category"] == "Molkerei"

    async def test_unbrauchbare_bezeichnung_ist_422(self, client) -> None:
        res = await client.post(
            "/api/aliases", json={"raw_name": "...", "category": "Käse"}, headers=AUTH
        )
        assert res.status_code == 422

    @pytest.mark.parametrize(
        ("method", "url"),
        [("get", "/api/aliases/lookup?name=X"), ("post", "/api/aliases")],
    )
    async def test_ohne_token_abgelehnt(self, client, method: str, url: str) -> None:
        res = await getattr(client, method)(url)
        assert res.status_code == 401
