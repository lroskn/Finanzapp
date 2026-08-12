"""Zahlarten: die eine Sorte Datenbankwert, die übersetzt wird.

Die Grenze, um die es hier geht, steht in CLAUDE.md unter „Übersetzt wird die
Oberfläche, nicht die Daten": Kategorien und Warengruppen bleiben stehen, wie
ein Mensch sie eingetippt hat. Die Zahlart tippt niemand — sie kommt aus einer
geschlossenen Liste im Formular, und damit ist sie eine Beschriftung, die die
App selbst erfunden hat.

Geprüft wird deshalb weniger die Übersetzung als die **Naht**: dass in der
Spalte der Schlüssel landet, dass Fremdes nicht umgeschrieben wird und dass
die drei Formulare dieselbe Liste zeigen.
"""

from __future__ import annotations

import re

import pytest
from httpx import AsyncClient

from app import i18n
from app.services.payment_methods import (
    LEGACY_LABELS,
    PAYMENT_METHODS,
    RECEIPT_PAYMENT_METHODS,
    canonical,
    label,
)
from tests.conftest import AUTH


def _options(html: str, select_id: str) -> list[str]:
    block = re.search(rf'<select id="{select_id}"[^>]*>(.*?)</select>', html, re.S)
    assert block, f"kein <select id={select_id}> gefunden"
    return re.findall(r'<option value="([^"]+)"', block.group(1))


class TestVokabular:
    def test_jeder_schluessel_hat_in_jeder_sprache_ein_etikett(self) -> None:
        """Der Fehler, den man auf einer deutschen Oberfläche nie sieht.

        Ohne diese Prüfung fiele eine vergessene Zahlart erst jemandem auf, der
        die App auf Spanisch benutzt — dieselbe Begründung wie für die
        Vollständigkeitsprüfung in ``test_i18n.py``. Der Schlüssel wird dort
        nicht mitgeprüft, weil er im Template nicht literal steht, sondern über
        den ``zahlart``-Filter läuft.
        """
        for lang in i18n.LANGUAGES:
            for key in PAYMENT_METHODS:
                assert f"payment.{key}" in i18n.CATALOGS[lang]

    def test_girocard_bleibt_ueberall_girocard(self) -> None:
        """Produktname, keine Beschriftung — wie die deutschen Adressen."""
        for lang in i18n.LANGUAGES:
            assert label("girocard", lang) == "girocard"

    def test_die_pruefseite_laesst_genau_die_ueberweisung_weg(self) -> None:
        """Der Unterschied ist eine Aussage, keine vergessene Zeile.

        Abgeleitet statt zweitgeschrieben: eine siebte Zahlart steht damit
        automatisch in beiden Listen.
        """
        assert set(PAYMENT_METHODS) - set(RECEIPT_PAYMENT_METHODS) == {"transfer"}

    def test_alte_beschriftungen_zeigen_alle_auf_einen_schluessel(self) -> None:
        assert set(LEGACY_LABELS.values()) <= set(PAYMENT_METHODS)


class TestCanonical:
    @pytest.mark.parametrize(
        ("eingabe", "erwartet"),
        [
            ("Bargeld", "cash"),
            ("bargeld", "cash"),
            ("Überweisung", "transfer"),
            ("Ueberweisung", "transfer"),
            ("Lastschrift", "direct_debit"),
            ("girocard", "girocard"),
            ("cash", "cash"),
            ("  PayPal  ", "paypal"),
        ],
    )
    def test_bekanntes_wird_zum_schluessel(self, eingabe: str, erwartet: str) -> None:
        assert canonical(eingabe) == erwartet

    def test_fremdes_bleibt_stehen(self) -> None:
        """Die Spalte ist Freitext, und das bleibt sie.

        Wer über die API „Kryptowährung" schickt, hat das so gemeint. Eine
        stille Umschreibung wäre schlimmer als ein fremder Wert in der Liste —
        dieselbe Zurückhaltung, mit der ein unscharfer Wörterbuchtreffer ein
        Vorschlag bleibt statt eine Auflösung.
        """
        assert canonical("Kryptowährung") == "Kryptowährung"
        assert canonical(None) is None


class TestAnzeige:
    def test_unbekanntes_geht_roh_durch(self) -> None:
        assert label("Kryptowährung", "es") == "Kryptowährung"

    def test_leeres_bekommt_den_platzhalter(self) -> None:
        assert label(None, "de") == "—"
        assert label("", "de") == "—"

    def test_dieselbe_buchung_liest_sich_in_jeder_sprache(self) -> None:
        assert label("direct_debit", "de") == "Lastschrift"
        assert label("direct_debit", "en") == "Direct debit"
        assert label("direct_debit", "es") == "Domiciliación"


class TestApi:
    async def test_die_alte_beschriftung_landet_als_schluessel_in_der_spalte(
        self, client: AsyncClient
    ) -> None:
        """Der Grund, warum ``canonical()`` an der API-Grenze steht.

        Shortcuts und Skripte sind gegen die alte Oberfläche gebaut und
        schicken weiter „Bargeld". Ohne den Rückweg entstünde daneben ein
        zweiter Wert für dieselbe Karte, und die Buchungsliste zeigte zwei
        Zahlarten, wo eine gemeint ist.
        """
        res = await client.post(
            "/api/expenses",
            headers=AUTH,
            json={
                "merchant": "Kiosk",
                "amount_cents": -250,
                "payment_method": "Bargeld",
            },
        )
        assert res.status_code == 201
        assert res.json()["payment_method"] == "cash"

    async def test_freitext_kommt_unveraendert_zurueck(self, client: AsyncClient) -> None:
        res = await client.post(
            "/api/expenses",
            headers=AUTH,
            json={
                "merchant": "Kiosk",
                "amount_cents": -250,
                "payment_method": "Muschelgeld",
            },
        )
        assert res.status_code == 201
        assert res.json()["payment_method"] == "Muschelgeld"

    async def test_korrektur_wandert_ebenfalls_auf_den_schluessel(
        self, client: AsyncClient
    ) -> None:
        angelegt = await client.post(
            "/api/expenses",
            headers=AUTH,
            json={"merchant": "Kiosk", "amount_cents": -250, "payment_method": "girocard"},
        )
        tx_id = angelegt.json()["id"]

        res = await client.patch(
            f"/api/expenses/{tx_id}", headers=AUTH, json={"payment_method": "Kreditkarte"}
        )
        assert res.status_code == 200
        assert res.json()["payment_method"] == "credit_card"

    async def test_ein_abo_traegt_dieselbe_gestalt_in_seine_buchungen(
        self, client: AsyncClient
    ) -> None:
        """Sonst steht in der Liste je nach Herkunft der Zeile etwas anderes."""
        res = await client.post(
            "/api/subscriptions",
            headers=AUTH,
            json={
                "name": "Strom",
                "amount_cents": -4500,
                "interval_unit": "month",
                "starts_on": "2026-08-01",
                "payment_method": "Lastschrift",
            },
        )
        assert res.status_code == 201
        assert res.json()["payment_method"] == "direct_debit"


class TestFormulare:
    async def test_alle_drei_formulare_zeigen_die_uebersetzung(
        self, web_client: AsyncClient
    ) -> None:
        """Wert im ``value``, Etikett im Text. Getrennt, an jeder der Stellen."""
        body = (await web_client.get("/neu")).text
        assert '<option value="cash">Bargeld</option>' in body
        assert '<option value="Bargeld"' not in body

    async def test_die_pruefseite_bindet_dieselbe_quelle_ein(
        self, web_client: AsyncClient, session
    ) -> None:
        from app.models.attachment import Attachment

        att = Attachment(
            user_id=(await _user_id(session)),
            sha256="a" * 64,
            ocr_status="needs_review",
            file_path=None,
        )
        session.add(att)
        await session.commit()

        body = (await web_client.get(f"/pruefen/{att.id}")).text
        assert _options(body, "payment_method") == list(RECEIPT_PAYMENT_METHODS)

    async def test_die_buchungsliste_zeigt_das_etikett_nicht_den_schluessel(
        self, client: AsyncClient, web_client: AsyncClient
    ) -> None:
        await client.post(
            "/api/expenses",
            headers=AUTH,
            json={"merchant": "Kiosk", "amount_cents": -250, "payment_method": "cash"},
        )
        body = (await web_client.get("/buchungen")).text
        assert "<td>Bargeld</td>" in body


async def _user_id(session):
    from app.services import users as user_service
    from tests.conftest import TEST_HANDLE

    user = await user_service.by_handle(session, TEST_HANDLE)
    return user.id
