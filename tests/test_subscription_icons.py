"""Abo-Icons: holen, prüfen, ablegen, ausliefern.

Kein echtes Netz — geholt wird über ``httpx.MockTransport``, wie beim
OCR-Dienst. Geprüft wird das, was die App selbst tut: welche Domains sie
überhaupt anfasst, woran sie ein Bild erkennt, und dass ein fremdes Icon
niemandem sonst gehört.
"""

from __future__ import annotations

import httpx
import pytest
from httpx import AsyncClient

from app.services import subscription_icons as icons
from tests.conftest import AUTH, OTHER_AUTH
from tests.test_subscriptions_api import _anlegen

# Die kleinsten gültigen Vertreter — es geht um die Magic Bytes, nicht um Bilder.
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
ICO = b"\x00\x00\x01\x00" + b"\x00" * 40
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 40
HTML = b"<!doctype html><html><body>Not found</body></html>"
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'


def _transport(routen: dict[str, tuple[int, bytes]]) -> httpx.MockTransport:
    """Antwortet je Pfad; alles Unbekannte wird 404."""

    def handler(request: httpx.Request) -> httpx.Response:
        status, body = routen.get(request.url.path, (404, b""))
        return httpx.Response(status, content=body,
                              headers={"content-type": "image/png"})

    return httpx.MockTransport(handler)


# --------------------------------------------------------------------------
# Was als Domain durchgeht
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("eingabe", "erwartet"),
    [
        ("netflix.com", "netflix.com"),
        ("  Netflix.COM  ", "netflix.com"),
        ("https://www.netflix.com/de/", "www.netflix.com"),
        ("http://netflix.com", "netflix.com"),
        ("netflix.com/browse?x=1", "netflix.com"),
    ],
)
def test_domain_wird_zurechtgeschnitten(eingabe: str, erwartet: str) -> None:
    assert icons.normalize_domain(eingabe) == erwartet


@pytest.mark.parametrize(
    "eingabe",
    [
        "ocr",  # interner Compose-Name
        "db",
        "localhost",
        "ocr:8080",  # Port
        "netflix .com",
        "",
        ".com",
        "netflix.",
    ],
)
def test_was_keine_oeffentliche_domain_ist_fliegt_raus(eingabe: str) -> None:
    """Ohne Punkt ist es ein Name aus dem eigenen Netz, kein Dienst im Internet."""
    with pytest.raises(icons.IconError):
        icons.normalize_domain(eingabe)


# --------------------------------------------------------------------------
# Erkennen am Inhalt
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("daten", "endung"),
    [(PNG, ".png"), (ICO, ".ico"), (JPEG, ".jpg"), (b"GIF89a" + b"\x00" * 10, ".gif")],
)
def test_bildformate_werden_erkannt(daten: bytes, endung: str) -> None:
    icon = icons.sniff(daten)
    assert icon is not None
    assert icon.extension == endung


def test_html_mit_bild_header_ist_kein_bild() -> None:
    """Der häufigste Fall bei einem fehlenden Favicon: eine Fehlerseite."""
    assert icons.sniff(HTML) is None


def test_svg_wird_abgelehnt() -> None:
    """Es käme von fremd und läge danach unter unserer eigenen Herkunft.

    In einem ``<img>`` wäre es harmlos, aber die Bild-URL ist direkt
    aufrufbar — und dort rendert der Browser SVG als Dokument samt
    ``<script>``.
    """
    assert icons.sniff(SVG) is None


# --------------------------------------------------------------------------
# Holen
# --------------------------------------------------------------------------


class TestHolen:
    async def test_nimmt_das_apple_touch_icon_zuerst(self) -> None:
        icon = await icons.fetch(
            "netflix.com",
            transport=_transport({
                "/apple-touch-icon.png": (200, PNG),
                "/favicon.ico": (200, ICO),
            }),
        )
        assert icon.extension == ".png"

    async def test_faellt_auf_favicon_zurueck(self) -> None:
        icon = await icons.fetch(
            "netflix.com", transport=_transport({"/favicon.ico": (200, ICO)})
        )
        assert icon.extension == ".ico"

    async def test_ohne_treffer_wirft_es(self) -> None:
        with pytest.raises(icons.IconError) as exc:
            await icons.fetch("netflix.com", transport=_transport({}))
        assert exc.value.key == "error.icon_not_found"

    async def test_html_statt_bild_gilt_als_kein_treffer(self) -> None:
        with pytest.raises(icons.IconError):
            await icons.fetch(
                "netflix.com", transport=_transport({"/favicon.ico": (200, HTML)})
            )

    async def test_zu_grosses_bild_wird_uebergangen(self) -> None:
        riesig = PNG + b"\x00" * (icons.MAX_ICON_BYTES + 1)
        with pytest.raises(icons.IconError):
            await icons.fetch(
                "netflix.com", transport=_transport({"/favicon.ico": (200, riesig)})
            )

    async def test_umleitung_ins_private_netz_wird_nicht_verfolgt(self) -> None:
        """Eine erlaubte Domain darf nicht per 302 auf 127.0.0.1 zeigen."""

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "netflix.com":
                return httpx.Response(302, headers={"location": "http://127.0.0.1/favicon.ico"})
            return httpx.Response(200, content=PNG)

        with pytest.raises(icons.IconError):
            await icons.fetch("netflix.com", transport=httpx.MockTransport(handler))

    async def test_ein_kaputter_server_ist_kein_absturz(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("weg")

        with pytest.raises(icons.IconError) as exc:
            await icons.fetch("netflix.com", transport=httpx.MockTransport(handler))
        assert exc.value.key == "error.icon_not_found"


# --------------------------------------------------------------------------
# Über die API
# --------------------------------------------------------------------------


class TestApi:
    async def test_hochladen_legt_das_bild_ab(self, client: AsyncClient, data_dir) -> None:
        abo = await _anlegen(client)
        response = await client.post(
            f"/api/subscriptions/{abo['id']}/icon",
            files={"file": ("logo.png", PNG, "image/png")},
            headers=AUTH,
        )
        assert response.status_code == 200, response.text
        assert response.json()["icon_source"] == "upload"

        # Der Benutzer steht im Pfad — wie bei den Belegen, und aus demselben
        # Grund: zwei Konten dürfen nicht in dieselbe Datei schreiben.
        pfad = response.json()["icon_path"]
        assert "/subscriptions/" in pfad
        assert abo["id"] in pfad

    async def test_hochgeladenes_bild_kommt_zurueck(self, client: AsyncClient) -> None:
        abo = await _anlegen(client)
        await client.post(
            f"/api/subscriptions/{abo['id']}/icon",
            files={"file": ("logo.png", PNG, "image/png")},
            headers=AUTH,
        )
        bild = await client.get(f"/api/subscriptions/{abo['id']}/icon", headers=AUTH)
        assert bild.status_code == 200
        assert bild.content == PNG
        assert bild.headers["content-type"] == "image/png"
        assert bild.headers["x-content-type-options"] == "nosniff"

    async def test_umbenanntes_html_wird_abgelehnt(self, client: AsyncClient) -> None:
        """Der Content-Type kommt vom Browser und sagt nichts über den Inhalt."""
        abo = await _anlegen(client)
        response = await client.post(
            f"/api/subscriptions/{abo['id']}/icon",
            files={"file": ("logo.png", HTML, "image/png")},
            headers=AUTH,
        )
        assert response.status_code == 400

    async def test_entfernen_geht_zurueck_zur_kachel(self, client: AsyncClient) -> None:
        abo = await _anlegen(client)
        await client.post(
            f"/api/subscriptions/{abo['id']}/icon",
            files={"file": ("logo.png", PNG, "image/png")},
            headers=AUTH,
        )
        response = await client.delete(
            f"/api/subscriptions/{abo['id']}/icon", headers=AUTH
        )
        assert response.status_code == 200
        assert response.json()["icon_path"] is None
        assert (
            await client.get(f"/api/subscriptions/{abo['id']}/icon", headers=AUTH)
        ).status_code == 404

    async def test_ohne_icon_ist_404(self, client: AsyncClient) -> None:
        abo = await _anlegen(client)
        response = await client.get(f"/api/subscriptions/{abo['id']}/icon", headers=AUTH)
        assert response.status_code == 404

    async def test_unsinnige_domain_ist_400(self, client: AsyncClient) -> None:
        abo = await _anlegen(client)
        response = await client.post(
            f"/api/subscriptions/{abo['id']}/icon/fetch",
            json={"domain": "ocr"},
            headers=AUTH,
        )
        assert response.status_code == 400

    async def test_fremdes_icon_ist_404(self, client: AsyncClient) -> None:
        """Dieselbe Regel wie beim Belegbild: fremd ist nicht 403, sondern 404."""
        abo = await _anlegen(client)
        await client.post(
            f"/api/subscriptions/{abo['id']}/icon",
            files={"file": ("logo.png", PNG, "image/png")},
            headers=AUTH,
        )
        for methode, pfad in [
            ("get", f"/api/subscriptions/{abo['id']}/icon"),
            ("delete", f"/api/subscriptions/{abo['id']}/icon"),
        ]:
            response = await getattr(client, methode)(pfad, headers=OTHER_AUTH)
            assert response.status_code == 404, f"{methode} {pfad}"

    async def test_seite_zeigt_das_bild_statt_der_kachel(
        self, client: AsyncClient, web_client
    ) -> None:
        abo = await _anlegen(client)
        await client.post(
            f"/api/subscriptions/{abo['id']}/icon",
            files={"file": ("logo.png", PNG, "image/png")},
            headers=AUTH,
        )
        body = (await web_client.get("/abos")).text
        assert f'src="/api/subscriptions/{abo["id"]}/icon"' in body
