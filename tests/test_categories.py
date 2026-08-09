"""Kategorien einer Buchung: Vokabular, Händlertabelle und die Buchungsliste.

Gemeint ist die Ebene „was war das für ein Einkauf?" (``Lebensmittel``), nicht
die Warengruppe einer einzelnen Bonzeile (``Käse``) — die steckt im Wörterbuch
und wird in ``tests/test_aliases.py`` geprüft.

Die Zuordnung Händler → Kategorie selbst läuft im Browser (siehe
``App.guessCategory`` in ``base.html``), damit es davon nur eine Fassung gibt.
Was hier geprüft wird, ist deshalb die Tabelle als *Daten*: dass ihre Schlüssel
die Form haben, die der Abgleich dort voraussetzt, und dass sie in kein
Vokabular zeigt, das es nicht gibt.
"""

from __future__ import annotations

from decimal import Decimal

from httpx import AsyncClient

from app.money import format_qty
from app.services.categories import (
    BASE_CATEGORIES,
    MERCHANT_CATEGORIES,
    transaction_categories,
)
from tests.conftest import AUTH


class TestVokabular:
    def test_startliste_ist_sortiert_und_doppelfrei(self) -> None:
        assert list(BASE_CATEGORIES) == sorted(set(BASE_CATEGORIES))

    def test_haendlertabelle_zeigt_nur_auf_bekannte_kategorien(self) -> None:
        """Ein Vorschlag, der nicht in der datalist steht, sieht aus wie ein Tippfehler."""
        unbekannt = set(MERCHANT_CATEGORIES.values()) - set(BASE_CATEGORIES)
        assert not unbekannt

    def test_schluessel_sind_klein_und_ascii(self) -> None:
        """Der Abgleich im Browser faltet kleinschreiben + ae/oe/ue/ss und sonst nichts.

        Ein Schlüssel mit Umlaut oder Großbuchstabe käme danach nie wieder zum
        Zug — und zwar lautlos, weil ein ausbleibender Vorschlag wie „kein
        Treffer" aussieht.
        """
        for key in MERCHANT_CATEGORIES:
            assert key == key.lower(), key
            assert key.isascii(), key

    async def test_vokabular_enthaelt_startliste_und_vergebenes(self, client, session) -> None:
        res = await client.post(
            "/api/expenses",
            json={
                "merchant": "Hofladen",
                "amount_cents": -1250,
                "payment_method": "Bargeld",
                "category": "Wochenmarkt",
            },
            headers=AUTH,
        )
        assert res.status_code == 201

        vokabular = await transaction_categories(session)
        assert set(BASE_CATEGORIES) <= set(vokabular)
        # Selbst getippt, nirgends registriert — und trotzdem beim nächsten Mal dabei.
        assert "Wochenmarkt" in vokabular
        assert vokabular == sorted(set(vokabular))


class TestMengenformat:
    def test_wirft_nachkommanullen_weg(self) -> None:
        # NUMERIC(10,3) liefert 2.000 auch dort, wo jemand schlicht 2 meinte.
        assert format_qty(Decimal("2.000")) == "2"

    def test_behaelt_echte_bruchteile(self) -> None:
        assert format_qty(Decimal("1.448")) == "1,448"

    def test_glatte_tausender_bleiben_ausgeschrieben(self) -> None:
        """normalize() macht aus 1000 sonst 1E+3."""
        assert format_qty(Decimal("1000")) == "1000"

    def test_ohne_menge(self) -> None:
        assert format_qty(None) == "—"


class TestBuchungsliste:
    async def _buchung(self, client, **overrides) -> dict:
        payload = {
            "merchant": "Lidl",
            "amount_cents": -500,
            "payment_method": "girocard",
            "category": "Lebensmittel",
            "line_items": [
                {"name": "MUESLI", "category": "Frühstück", "total_cents": -300},
                {"name": "BADEJUNGE SCH.", "category": "Käse", "total_cents": -200},
            ],
        }
        payload.update(overrides)
        res = await client.post("/api/expenses", json=payload, headers=AUTH)
        assert res.status_code == 201
        return res.json()

    async def test_kategorie_steht_in_der_liste(self, web_client: AsyncClient) -> None:
        await self._buchung(web_client)

        page = await web_client.get("/buchungen")
        assert page.status_code == 200
        assert "Lebensmittel" in page.text

    async def test_die_beiden_ebenen_heissen_verschieden(self, web_client: AsyncClient) -> None:
        """„Kategorie" für die Buchung, „Warengruppe" für die Position.

        Der ganze Zweck der zwei Wörter ist, dass niemand die Ebenen
        verwechselt. Eine Spaltenüberschrift, die zurück auf „Kategorie"
        rutscht, hebt das auf, ohne dass ein Test es sonst merken würde.
        """
        await self._buchung(web_client)
        page = (await web_client.get("/buchungen")).text

        assert "<th>Kategorie</th>" in page          # Buchungsliste
        assert "<th>Warengruppe</th>" in page        # Detail-Fenster
        assert "Oberkategorie" not in page

    async def test_buchung_mit_positionen_ist_anklickbar(self, web_client: AsyncClient) -> None:
        created = await self._buchung(web_client)

        page = (await web_client.get("/buchungen")).text
        assert f'data-detail="detail-{created["id"]}"' in page
        assert f'<template id="detail-{created["id"]}">' in page
        # Die Positionen stehen samt Warengruppe im Fenster, nicht nur die Summe.
        assert "BADEJUNGE SCH." in page
        assert "Käse" in page
        assert "2 Elemente" in page

    async def test_zaehler_wird_im_singular_gebeugt(self, web_client: AsyncClient) -> None:
        """„1 Elemente" ist der Klassiker, den niemand beim Bauen bemerkt."""
        await self._buchung(
            web_client,
            amount_cents=-300,
            line_items=[{"name": "MUESLI", "total_cents": -300}],
        )
        page = (await web_client.get("/buchungen")).text
        assert "1 Element<" in page
        assert "1 Elemente" not in page

    async def test_buchung_ohne_positionen_bleibt_stumm(self, web_client: AsyncClient) -> None:
        """Ein Klick, der ein leeres Fenster öffnet, ärgert mehr als eine tote Zeile."""
        created = await self._buchung(web_client, line_items=[], amount_cents=-500)

        page = (await web_client.get("/buchungen")).text
        assert f'data-detail="detail-{created["id"]}"' not in page
        assert f'<template id="detail-{created["id"]}">' not in page

    async def test_liste_verraet_den_token_nicht(self, web_client: AsyncClient) -> None:
        """Die Positionen kommen serverseitig mit — der Token bleibt trotzdem draußen."""
        from tests.conftest import API_TOKEN

        await self._buchung(web_client)
        assert API_TOKEN not in (await web_client.get("/buchungen")).text
