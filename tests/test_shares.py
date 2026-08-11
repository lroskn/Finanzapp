"""Geteilte Kosten: Aufteilung, Salden, Ausgleich.

Der Kern ist das **Vorzeichen**. Es steht in der DB aus Sicht des
Buchungsbesitzers und muss für den Gegenpart gedreht werden; eine Drehung zu
viel oder zu wenig verwandelt eine Forderung still in eine Schuld. Deshalb
prüft fast jeder Test hier beide Seiten.
"""

from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient

from app.models.share import MODE_EVEN, MODE_FULL, MODE_REVERSE
from app.services import shares as share_service
from tests.conftest import AUTH, OTHER_AUTH, owner_id


def _payload(**overrides) -> dict:
    return {
        "merchant": "Rewe",
        "amount_cents": -2000,
        "currency": "EUR",
        "payment_method": "girocard",
        **overrides,
    }


async def _ids(client: AsyncClient) -> tuple[str, str]:
    """Die Benutzer-IDs beider Testkonten."""
    meine = (await client.get("/api/me", headers=AUTH)).json()["public_id"]
    andere = (await client.get("/api/me", headers=OTHER_AUTH)).json()["public_id"]
    return meine, andere


async def _teile(client: AsyncClient, mode: str = MODE_EVEN, cents: int = -2000) -> dict:
    """Legt eine Buchung an und teilt sie mit dem zweiten Benutzer."""
    _, andere = await _ids(client)
    tx = (
        await client.post("/api/expenses", json=_payload(amount_cents=cents), headers=AUTH)
    ).json()

    res = await client.post(
        f"/api/expenses/{tx['id']}/share",
        json={"counterpart_public_id": andere, "mode": mode},
        headers=AUTH,
    )
    assert res.status_code == 201, res.text
    return res.json()


# --------------------------------------------------------------------------- #
# Aufteilung
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("mode", "erwartet"),
    [(MODE_EVEN, 1000), (MODE_FULL, 2000), (MODE_REVERSE, -2000)],
)
def test_modus_rechnet_den_betrag(mode: str, erwartet: int) -> None:
    """Eine Ausgabe von 20,00 EUR steht als −2000 in der DB."""
    assert share_service.amount_for_mode(mode, -2000) == erwartet


def test_halbe_cent_gehen_zulasten_des_besitzers() -> None:
    """Kaufmännisch runden wie überall — 5,01 EUR halbiert ist 2,51 EUR."""
    assert share_service.amount_for_mode(MODE_EVEN, -501) == 251


def test_einnahme_dreht_die_richtung_mit() -> None:
    """Wer eine Erstattung für zwei kassiert hat, schuldet die Hälfte weiter."""
    assert share_service.amount_for_mode(MODE_EVEN, 2000) == -1000


# --------------------------------------------------------------------------- #
# Teilen über die API
# --------------------------------------------------------------------------- #


async def test_teilen_erzeugt_beiden_seiten_denselben_posten(client: AsyncClient) -> None:
    await _teile(client, MODE_EVEN)

    meins = (await client.get("/api/shares", headers=AUTH)).json()
    fremd = (await client.get("/api/shares", headers=OTHER_AUTH)).json()

    assert len(meins) == 1
    assert len(fremd) == 1
    # Derselbe Posten, entgegengesetztes Vorzeichen.
    assert meins[0]["amount_cents"] == 1000
    assert fremd[0]["amount_cents"] == -1000
    assert meins[0]["id"] == fremd[0]["id"]
    assert meins[0]["is_owner"] is True
    assert fremd[0]["is_owner"] is False


async def test_ich_schulde_dreht_die_richtung(client: AsyncClient) -> None:
    await _teile(client, MODE_REVERSE)

    meins = (await client.get("/api/shares", headers=AUTH)).json()
    fremd = (await client.get("/api/shares", headers=OTHER_AUTH)).json()

    assert meins[0]["amount_cents"] == -2000  # ich schulde
    assert fremd[0]["amount_cents"] == 2000  # der andere bekommt


async def test_unbekannte_benutzer_id_ist_404(client: AsyncClient) -> None:
    tx = (await client.post("/api/expenses", json=_payload(), headers=AUTH)).json()

    res = await client.post(
        f"/api/expenses/{tx['id']}/share",
        json={"counterpart_public_id": "ZZZZZ"},
        headers=AUTH,
    )
    assert res.status_code == 404


async def test_mit_sich_selbst_teilen_geht_nicht(client: AsyncClient) -> None:
    meine, _ = await _ids(client)
    tx = (await client.post("/api/expenses", json=_payload(), headers=AUTH)).json()

    res = await client.post(
        f"/api/expenses/{tx['id']}/share",
        json={"counterpart_public_id": meine},
        headers=AUTH,
    )
    assert res.status_code == 409


async def test_zweimal_teilen_verdoppelt_die_schuld_nicht(client: AsyncClient) -> None:
    share = await _teile(client)
    _, andere = await _ids(client)

    zweiter = await client.post(
        f"/api/expenses/{share['transaction_id']}/share",
        json={"counterpart_public_id": andere},
        headers=AUTH,
    )
    assert zweiter.status_code == 409


async def test_betrag_schlaegt_den_modus(client: AsyncClient) -> None:
    """Der gespeicherte Wert ist Cent, nicht die Regel — 30/70 ist damit
    reine Oberfläche und braucht keine Migration."""
    _, andere = await _ids(client)
    tx = (
        await client.post("/api/expenses", json=_payload(amount_cents=-1000), headers=AUTH)
    ).json()

    res = await client.post(
        f"/api/expenses/{tx['id']}/share",
        json={"counterpart_public_id": andere, "mode": MODE_EVEN, "amount_cents": 300},
        headers=AUTH,
    )

    assert res.status_code == 201
    assert res.json()["amount_cents"] == 300


# --------------------------------------------------------------------------- #
# Salden
# --------------------------------------------------------------------------- #


async def test_saldo_verrechnet_beide_richtungen(client: AsyncClient) -> None:
    """Ich lege 20 aus (er schuldet 10), er legt 6 aus (ich schulde 3)."""
    meine, andere = await _ids(client)

    await _teile(client, MODE_EVEN, cents=-2000)

    seins = (
        await client.post("/api/expenses", json=_payload(amount_cents=-600), headers=OTHER_AUTH)
    ).json()
    await client.post(
        f"/api/expenses/{seins['id']}/share",
        json={"counterpart_public_id": meine, "mode": MODE_EVEN},
        headers=OTHER_AUTH,
    )

    meins = (await client.get("/api/shares/balances", headers=AUTH)).json()
    fremd = (await client.get("/api/shares/balances", headers=OTHER_AUTH)).json()

    assert len(meins) == 1
    assert meins[0]["net_cents"] == 700  # 1000 − 300
    assert meins[0]["open_count"] == 2
    assert meins[0]["counterpart"]["public_id"] == andere

    # Spiegelbildlich, ohne dass irgendwo doppelt gedreht wird.
    assert fremd[0]["net_cents"] == -700


async def test_beglichene_posten_zaehlen_nicht_mehr_im_saldo(client: AsyncClient) -> None:
    share = await _teile(client)

    assert (await client.get("/api/shares/balances", headers=AUTH)).json()[0][
        "net_cents"
    ] == 1000

    res = await client.post(f"/api/shares/{share['id']}/settle", headers=AUTH)
    assert res.status_code == 200

    assert (await client.get("/api/shares/balances", headers=AUTH)).json() == []


async def test_auch_der_schuldner_darf_ausgleichen(client: AsyncClient) -> None:
    """Wer bezahlt hat, weiß es zuerst — er muss nicht auf den anderen warten."""
    share = await _teile(client)

    res = await client.post(f"/api/shares/{share['id']}/settle", headers=OTHER_AUTH)
    assert res.status_code == 200
    assert res.json()["settled_at"] is not None


async def test_ausgleich_laesst_sich_zuruecknehmen(client: AsyncClient) -> None:
    share = await _teile(client)
    await client.post(f"/api/shares/{share['id']}/settle", headers=AUTH)

    res = await client.post(f"/api/shares/{share['id']}/settle?settled=false", headers=AUTH)

    assert res.json()["settled_at"] is None
    assert (await client.get("/api/shares/balances", headers=AUTH)).json()[0][
        "net_cents"
    ] == 1000


async def test_nur_der_besitzer_darf_die_teilung_entfernen(client: AsyncClient) -> None:
    """Sonst löschte der Schuldner die Forderung gegen sich selbst weg."""
    share = await _teile(client)

    verweigert = await client.delete(f"/api/shares/{share['id']}", headers=OTHER_AUTH)
    assert verweigert.status_code == 403

    erlaubt = await client.delete(f"/api/shares/{share['id']}", headers=AUTH)
    assert erlaubt.status_code == 204
    assert (await client.get("/api/shares", headers=OTHER_AUTH)).json() == []


async def test_fremde_anteile_sind_unsichtbar(client: AsyncClient) -> None:
    """Ein Anteil geht nur die beiden Beteiligten etwas an."""
    share = await _teile(client)

    # Ein dritter Benutzer sieht ihn nicht — hier über die Rückgabe geprüft,
    # dass die Liste ausschließlich Beteiligung zeigt.
    for headers in (AUTH, OTHER_AUTH):
        ids = [s["id"] for s in (await client.get("/api/shares", headers=headers)).json()]
        assert ids == [share["id"]]


# --------------------------------------------------------------------------- #
# Zuletzt geteilt
# --------------------------------------------------------------------------- #


async def test_empfohlene_entstehen_erst_durch_teilen(client: AsyncClient) -> None:
    """Es gibt bewusst kein Verzeichnis aller Konten auf dem Host.

    Vor dem ersten Teilen ist die Liste leer — auch wenn der andere Benutzer
    längst existiert.
    """
    leer = (await client.get("/api/shares/counterparts", headers=AUTH)).json()
    assert leer == []

    await _teile(client)

    danach = (await client.get("/api/shares/counterparts", headers=AUTH)).json()
    _, andere = await _ids(client)
    assert [c["public_id"] for c in danach] == [andere]


async def test_empfohlene_erscheinen_auch_beim_gegenpart(client: AsyncClient) -> None:
    await _teile(client)

    meine, _ = await _ids(client)
    seins = (await client.get("/api/shares/counterparts", headers=OTHER_AUTH)).json()

    assert [c["public_id"] for c in seins] == [meine]


async def test_beglichene_posten_bleiben_in_den_empfohlenen(client: AsyncClient) -> None:
    """Die Liste beantwortet „mit wem hatte ich zu tun", nicht „wer schuldet mir"."""
    share = await _teile(client)
    await client.post(f"/api/shares/{share['id']}/settle", headers=AUTH)

    assert len((await client.get("/api/shares/counterparts", headers=AUTH)).json()) == 1


# --------------------------------------------------------------------------- #
# Seite
# --------------------------------------------------------------------------- #


def _saldenbereich(page: str) -> str:
    """Nur die Saldenkarten oben.

    Die Postenliste darunter zeigt Buchungsbeträge, und die sind bei Ausgaben
    berechtigterweise negativ — ohne diese Eingrenzung prüfte ein Test auf
    „kein Minuszeichen" die falsche Stelle.
    """
    start = page.find('<div class="cards">')
    if start == -1:
        return ""
    return page[start : page.find("<h2>", start)]


async def test_geteilt_seite_nennt_die_richtung_im_klartext(
    web_client: AsyncClient, other_user
) -> None:
    """Die Richtung steht als Satz da, der Betrag ohne Vorzeichen.

    Ein „−10,00 EUR" zwänge jedes Mal dazu, aus dem Minus zurückzuübersetzen,
    wer wem etwas schuldet — und das ist die einzige Frage, die diese Seite
    beantwortet.
    """
    await _teile(web_client, MODE_EVEN, cents=-2000)

    page = (await web_client.get("/geteilt")).text
    karten = _saldenbereich(page)

    assert f"{other_user.label} schuldet dir" in karten
    assert "10,00 EUR" in karten
    assert "-10,00 EUR" not in karten
    assert "1 offener Posten" in karten
    # Die Aufteilung steht an der Zeile darunter, nicht auf der Karte.
    assert "50/50" in page


async def test_geteilt_seite_zeigt_auch_die_gegenrichtung(
    web_client: AsyncClient, other_user
) -> None:
    await _teile(web_client, MODE_REVERSE, cents=-2000)

    karten = _saldenbereich((await web_client.get("/geteilt")).text)

    assert f"Du schuldest {other_user.label}" in karten
    assert "20,00 EUR" in karten
    assert "-20,00 EUR" not in karten


async def test_buchungsliste_bietet_den_teilen_knopf_und_den_dialog(
    web_client: AsyncClient,
) -> None:
    """Knopf und Dialog müssen zusammen auf der Seite landen.

    Der Dialog steckt in einem eigenen Teilstück; wird das Include vergessen,
    sind die Knöpfe da und tun nichts.
    """
    tx = (
        await web_client.post("/api/expenses", json=_payload(), headers=AUTH)
    ).json()

    page = (await web_client.get("/buchungen")).text

    assert f'data-share="{tx["id"]}"' in page
    assert '<dialog id="teilen"' in page


async def test_geteilte_buchung_zeigt_marke_und_behaelt_den_knopf(
    web_client: AsyncClient,
) -> None:
    """Geteilt heißt sichtbar, aber nicht abgeschlossen.

    Der Knopf bleibt, seit ein Anteil sich auf einzelne Elemente beziehen kann:
    den Wein mit dem einen teilen und den Rest mit jemand anderem ist genau der
    Fall, für den die Elementauswahl da ist. Ein zweiter Anteil **mit derselben
    Person** läuft weiterhin in die 409 des Unique-Constraints.
    """
    share = await _teile(web_client)

    page = (await web_client.get("/buchungen")).text

    assert f'data-share="{share["transaction_id"]}"' in page
    assert "geteilt</a>" in page


async def test_einstellungen_zeigen_die_benutzer_id(web_client: AsyncClient) -> None:
    me = (await web_client.get("/api/me", headers=AUTH)).json()

    page = (await web_client.get("/einstellungen")).text

    # Die ID ist zum Weitergeben da und steht deshalb direkt im Markup …
    assert me["public_id"] in page
    # … der Token nicht: den holt die Seite erst auf Klick von /api/me.
    assert me["api_token"] not in page


# --------------------------------------------------------------------------- #
# Elemente einzeln teilen
# --------------------------------------------------------------------------- #


async def _mit_elementen(client: AsyncClient, items: list[tuple[str, int]]) -> dict:
    """Eine Buchung mit Elementen. Die Summe muss auf den Betrag aufgehen."""
    return (
        await client.post(
            "/api/expenses",
            json=_payload(
                amount_cents=sum(cents for _, cents in items),
                line_items=[
                    {"name": name, "total_cents": cents} for name, cents in items
                ],
            ),
            headers=AUTH,
        )
    ).json()


async def test_nur_ein_element_teilen(client: AsyncClient) -> None:
    """Der Anteil rechnet über die Auswahl, nicht über die ganze Buchung."""
    _, andere = await _ids(client)
    tx = await _mit_elementen(client, [("Wein", -1200), ("Brot", -300)])
    wein = next(i for i in tx["line_items"] if i["name"] == "Wein")

    res = await client.post(
        f"/api/expenses/{tx['id']}/share",
        json={
            "counterpart_public_id": andere,
            "mode": MODE_EVEN,
            "line_item_ids": [wein["id"]],
        },
        headers=AUTH,
    )

    assert res.status_code == 201, res.text
    # Die Hälfte von 12,00 EUR — das Brot bleibt außen vor.
    assert res.json()["amount_cents"] == 600
    assert res.json()["item_count"] == 1


async def test_fremdes_element_wird_abgelehnt(client: AsyncClient) -> None:
    """Eine Element-ID aus einer anderen Buchung ist kein gültiger Anteil."""
    _, andere = await _ids(client)
    eine = await _mit_elementen(client, [("Wein", -1200)])
    andere_buchung = await _mit_elementen(client, [("Brot", -300)])

    res = await client.post(
        f"/api/expenses/{eine['id']}/share",
        json={
            "counterpart_public_id": andere,
            "line_item_ids": [andere_buchung["line_items"][0]["id"]],
        },
        headers=AUTH,
    )

    assert res.status_code == 409


async def test_ganze_buchung_verteilt_sich_trotzdem_auf_die_elemente(
    client: AsyncClient, session
) -> None:
    """Ohne Auswahl ist die Buchung gemeint — aufgeschlüsselt wird sie trotzdem.

    Sonst fehlte der Warengruppen-Aufschlüsselung der Auswertung genau der
    abgegebene Betrag, und die Liste zeigte mehr, als der Ring behauptet.
    """
    _, andere = await _ids(client)
    tx = await _mit_elementen(client, [("Wein", -1200), ("Brot", -300)])

    res = await client.post(
        f"/api/expenses/{tx['id']}/share",
        json={"counterpart_public_id": andere, "mode": MODE_EVEN},
        headers=AUTH,
    )

    assert res.json()["item_count"] == 2
    share = await share_service.find_for_user(
        session, uuid.UUID(res.json()["id"]), await owner_id(session)
    )
    assert sum(i.amount_cents for i in share.items) == share.amount_cents == 750


@pytest.mark.parametrize(
    ("total", "gewichte", "erwartet"),
    [
        (750, [1200, 300], [600, 150]),
        # Ein Cent bleibt übrig und geht an die größte Zeile.
        (100, [1, 1, 1], [34, 33, 33]),
        # Negativ (Modus „Ich schulde") verteilt sich genauso.
        (-750, [1200, 300], [-600, -150]),
        (7, [0, 0], [7, 0]),
    ],
)
def test_verteilung_verliert_keinen_cent(
    total: int, gewichte: list[int], erwartet: list[int]
) -> None:
    verteilt = share_service.distribute(total, gewichte)
    assert verteilt == erwartet
    assert sum(verteilt) == total


# --------------------------------------------------------------------------- #
# Die Buchung landet auf beiden Seiten
# --------------------------------------------------------------------------- #


async def _sitzung(client: AsyncClient, handle: str) -> AsyncClient:
    """Ein zweiter Browser-Client, angemeldet als jemand anderes."""
    from app.db.session import get_sessionmaker
    from app.services import sessions as session_service
    from app.services import users as user_service

    async with get_sessionmaker()() as s:
        user = await user_service.by_handle(s, handle)
        raw = await session_service.create(s, user, user_agent="pytest")

    client.cookies.set(session_service.COOKIE_NAME, raw)
    return client


async def test_teilen_kuerzt_die_eigene_ausgabe(web_client: AsyncClient) -> None:
    """Wer 20 EUR auslegt und die Hälfte teilt, hat 10 EUR ausgegeben."""
    await _teile(web_client, MODE_EVEN, cents=-2000)

    page = (await web_client.get("/buchungen")).text

    assert "-10,00 EUR" in page
    # Der volle Betrag bleibt als Kontext daneben stehen.
    assert "20,00 EUR" in page


async def test_gegenpart_sieht_den_posten_in_seiner_buchungsliste(
    client: AsyncClient, other_user
) -> None:
    """Der Kern des Ganzen: geteilt heißt, es steht beim anderen in der Liste."""
    await _teile(client, MODE_EVEN, cents=-2000)

    fremd = await _sitzung(client, other_user.handle)
    page = (await fremd.get("/buchungen")).text

    assert "Rewe" in page
    assert "-10,00 EUR" in page


async def test_gegenpart_sieht_nur_die_geteilten_elemente(
    client: AsyncClient, other_user
) -> None:
    """Drei von acht geteilt heißt: der andere sieht drei, nicht acht."""
    _, andere = await _ids(client)
    tx = await _mit_elementen(client, [("Wein", -1200), ("Brot", -300)])
    wein = next(i for i in tx["line_items"] if i["name"] == "Wein")

    await client.post(
        f"/api/expenses/{tx['id']}/share",
        json={"counterpart_public_id": andere, "line_item_ids": [wein["id"]]},
        headers=AUTH,
    )

    fremd = await _sitzung(client, other_user.handle)
    page = (await fremd.get("/buchungen")).text

    assert "Wein" in page
    assert "Brot" not in page


async def test_zuruecknehmen_raeumt_die_zeile_beim_anderen_weg(
    client: AsyncClient, other_user
) -> None:
    """Die Zeile ist eine Ableitung, keine zweite Buchung."""
    share = await _teile(client, MODE_EVEN, cents=-2000)
    await client.delete(f"/api/shares/{share['id']}", headers=AUTH)

    fremd = await _sitzung(client, other_user.handle)
    page = (await fremd.get("/buchungen")).text

    assert "Rewe" not in page
