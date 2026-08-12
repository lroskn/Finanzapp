"""Auth: /api braucht Token oder Sitzung, HTML-Seiten brauchen eine Sitzung.

Offen bleiben nur ``/health`` und ``/login`` — alles andere leitet ohne
Anmeldung auf die Anmeldeseite um bzw. antwortet mit 401.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from tests.conftest import API_TOKEN, AUTH

API_ROUTES = [
    ("GET", "/api/expenses"),
    ("POST", "/api/expenses"),
    ("POST", "/api/receipts"),
]


@pytest.mark.parametrize(("method", "path"), API_ROUTES)
async def test_ohne_token_401(client: AsyncClient, method: str, path: str) -> None:
    response = await client.request(method, path)
    assert response.status_code == 401
    # Der Header gehört laut RFC 9110 zu jeder 401 dazu.
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize(("method", "path"), API_ROUTES)
async def test_falscher_token_401(client: AsyncClient, method: str, path: str) -> None:
    response = await client.request(method, path, headers={"Authorization": "Bearer falsch"})
    assert response.status_code == 401


async def test_falsches_schema_401(client: AsyncClient) -> None:
    # Basic statt Bearer, mit korrektem Tokenwert — darf nicht durchgehen.
    response = await client.get("/api/expenses", headers={"Authorization": f"Basic {API_TOKEN}"})
    assert response.status_code == 401


async def test_token_als_praefix_reicht_nicht(client: AsyncClient) -> None:
    response = await client.get(
        "/api/expenses", headers={"Authorization": f"Bearer {API_TOKEN[:-1]}"}
    )
    assert response.status_code == 401


async def test_gueltiger_token_200(client: AsyncClient) -> None:
    response = await client.get("/api/expenses", headers=AUTH)
    assert response.status_code == 200


async def test_health_ist_offen(client: AsyncClient) -> None:
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


async def test_anmeldeseite_ist_offen(client: AsyncClient) -> None:
    response = await client.get("/login")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]


WEB_ROUTES = [
    "/",
    "/buchungen",
    "/neu",
    "/pruefen",
    "/geteilt",
    "/einstellungen",
    # Das Teilstück für das Einstellungsfenster. Es liefert Benutzer-ID und
    # Sitzungsliste aus und hängt deshalb an derselben Prüfung wie die Seite.
    "/einstellungen/inhalt",
]


@pytest.mark.parametrize("path", WEB_ROUTES)
async def test_html_seiten_leiten_ohne_sitzung_um(client: AsyncClient, path: str) -> None:
    """Keine 401 im Browser, sondern eine Umleitung auf die Anmeldung.

    Eine 401 wäre für einen Menschen eine leere weiße Seite.
    """
    response = await client.get(path, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login?next=")


async def test_umleitung_merkt_sich_das_ziel(client: AsyncClient) -> None:
    response = await client.get("/buchungen", follow_redirects=False)
    assert response.headers["location"] == "/login?next=%2Fbuchungen"


async def test_startseite_mit_sitzung(web_client: AsyncClient) -> None:
    """Die Startseite ist die Auswertung, nicht mehr die Buchungsliste."""
    response = await web_client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Auswertung" in response.text


async def test_buchungsliste_mit_sitzung(web_client: AsyncClient) -> None:
    response = await web_client.get("/buchungen")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]


async def test_erfassungsseite_mit_sitzung(web_client: AsyncClient) -> None:
    response = await web_client.get("/neu")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]


@pytest.mark.parametrize("path", WEB_ROUTES)
async def test_keine_seite_enthaelt_den_token(web_client: AsyncClient, path: str) -> None:
    """Der Server backt den API-Token nirgends ins HTML.

    Auch nicht auf der Einstellungsseite, die ihn anzeigt: dort wird er per
    fetch von /api/me geholt, sobald jemand danach fragt. Sonst stünde er im
    Seitenquelltext jeder Sitzung, die die Seite je geöffnet hat.
    """
    response = await web_client.get(path)
    assert response.status_code == 200
    assert API_TOKEN not in response.text


async def test_offene_umleitung_wird_abgewiesen(client: AsyncClient) -> None:
    """``?next=`` darf nur seiteninterne Ziele annehmen.

    Sonst wäre die Anmeldeseite eine Phishing-Brücke: der Link zeigt auf den
    eigenen Host und landet woanders.
    """
    for evil in ("https://example.invalid/", "//example.invalid/", "javascript:alert(1)"):
        response = await client.get(f"/login?next={evil}")
        assert response.status_code == 200
        assert "example.invalid" not in response.text


@pytest.mark.parametrize("path", WEB_ROUTES)
async def test_app_helfer_stehen_vor_ihrer_benutzung(
    web_client: AsyncClient, path: str
) -> None:
    """``window.App`` muss definiert sein, bevor irgendein Skript es anfasst.

    Eingebundene Teilstücke wie ``_teilen_dialog.html`` bringen ihr eigenes
    ``<script>`` mit und landen damit im content-Block — also **oberhalb** des
    Seitenendes. Stand die Definition dort unten, war ``window.App`` in solchen
    Skripten ``undefined``, und der erste Aufruf warf beim Klick. Genau so hat
    der Teilen-Knopf eine Weile nichts getan, ohne dass beim Rendern etwas
    aufgefallen wäre.

    Deshalb die Prüfung auf der **gerenderten** Seite und nicht im Template:
    entscheidend ist die Reihenfolge im ausgelieferten Dokument.
    """
    html = (await web_client.get(path)).text
    if "window.App" not in html:
        return

    definition = html.find("window.App = ")
    assert definition != -1, "window.App wird benutzt, aber nirgends definiert"
    # Die erste Erwähnung überhaupt muss die Definition sein.
    assert html.find("window.App") == definition, (
        f"{path}: window.App wird vor der Definition angefasst"
    )


# --------------------------------------------------------------------------- #
# Einstellungen als Fenster
# --------------------------------------------------------------------------- #


async def test_einstellungsfenster_liegt_auf_jeder_seite(web_client: AsyncClient) -> None:
    """Das Fenster gehört zu base.html, nicht zu einer einzelnen Seite.

    Es ist beim Ausliefern leer — der Inhalt kommt erst beim Öffnen.
    """
    for path in ["/", "/buchungen", "/geteilt"]:
        page = (await web_client.get(path)).text
        assert '<dialog id="einstellungen"' in page, path
        # Die Sitzungsliste steckt ausdrücklich *nicht* im Markup jeder Seite.
        # Geprüft wird das Element, nicht der Name: der steht in base.html auch
        # in einem JS-Kommentar, und der ist kein Markup.
        assert "<div data-settings>" not in page, path


async def test_teilstueck_kommt_ohne_seitengeruest(web_client: AsyncClient) -> None:
    res = await web_client.get("/einstellungen/inhalt")

    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]
    assert "<html" not in res.text
    assert "data-settings" in res.text
    # Im Fenster ist die Überschrift eine Ebene tiefer: die Seite darum herum
    # hat ihre h1 schon.
    assert "<h2>" in res.text
    assert "<h1>" not in res.text


async def test_teilstueck_und_seite_zeigen_dasselbe(web_client: AsyncClient) -> None:
    """Eine Fassung des Markups, zwei Wege dorthin.

    Beide müssen die Benutzer-ID zeigen und beide den Token verschweigen — er
    wird erst auf Klick von /api/me geholt.
    """
    me = (await web_client.get("/api/me", headers=AUTH)).json()

    seite = (await web_client.get("/einstellungen")).text
    fenster = (await web_client.get("/einstellungen/inhalt")).text

    for markup in (seite, fenster):
        assert me["public_id"] in markup
        assert me["api_token"] not in markup
        assert 'data-act="reveal"' in markup
