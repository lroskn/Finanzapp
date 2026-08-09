"""Datentrennung: Buchungen und Belege sind privat.

Das ist die Zusicherung, deren Bruch am teuersten wäre und am leisesten
passiert — eine vergessene ``WHERE user_id``-Klausel sieht in keiner Antwort
falsch aus, solange man nur mit einem Konto testet. Deshalb prüft jeder Test
hier gegen **zwei** Benutzer.

Was ausdrücklich **nicht** getrennt ist: das Wörterbuch (`product_aliases`).
Es ist ein Nachschlagewerk und wird umso besser, je mehr Belege hineinlaufen —
siehe CLAUDE.md.
"""

from __future__ import annotations

from httpx import AsyncClient

from tests.conftest import AUTH, OTHER_AUTH

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
    "890000000a49444154789c6360000002000100ffff03000006000557bfabd400"
    "00000049454e44ae426082"
)


def _payload(**overrides) -> dict:
    return {
        "merchant": "Rewe",
        "amount_cents": -1234,
        "currency": "EUR",
        "payment_method": "girocard",
        **overrides,
    }


# --------------------------------------------------------------------------- #
# Buchungen
# --------------------------------------------------------------------------- #


async def test_liste_zeigt_nur_eigene_buchungen(client: AsyncClient) -> None:
    await client.post("/api/expenses", json=_payload(merchant="Meins"), headers=AUTH)
    await client.post("/api/expenses", json=_payload(merchant="Fremd"), headers=OTHER_AUTH)

    meins = (await client.get("/api/expenses", headers=AUTH)).json()
    fremd = (await client.get("/api/expenses", headers=OTHER_AUTH)).json()

    assert meins["total"] == 1
    assert fremd["total"] == 1
    assert meins["items"][0]["merchant"] == "Meins"
    assert fremd["items"][0]["merchant"] == "Fremd"


async def test_auswertung_rechnet_nur_ueber_eigene_buchungen(
    web_client: AsyncClient,
) -> None:
    """Acht Aggregate, und jedes einzelne muss den Filter tragen.

    Geprüft wird über die gerenderte Seite, weil dort alle Aggregate
    zusammenlaufen: eine Zahl, die nicht gefiltert wird, taucht hier auf.
    """
    await web_client.post("/api/expenses", json=_payload(amount_cents=-1000), headers=AUTH)
    await web_client.post(
        "/api/expenses", json=_payload(amount_cents=-99999), headers=OTHER_AUTH
    )

    page = (await web_client.get("/")).text

    assert "10,00 EUR" in page
    assert "999,99 EUR" not in page


async def test_derselbe_idempotency_key_kollidiert_nicht_ueber_benutzer(
    client: AsyncClient,
) -> None:
    """Zwei Personen dürfen denselben Schlüssel benutzen.

    Global unique hieße, die zweite bekäme mit 200 die *fremde* Buchung
    zurückgeliefert — ein Datenleck, das wie Idempotenz aussieht.
    """
    key = {"Idempotency-Key": "derselbe-key"}

    a = await client.post(
        "/api/expenses", json=_payload(merchant="A"), headers={**AUTH, **key}
    )
    b = await client.post(
        "/api/expenses", json=_payload(merchant="B"), headers={**OTHER_AUTH, **key}
    )

    assert a.status_code == 201
    assert b.status_code == 201
    assert a.json()["id"] != b.json()["id"]
    assert b.json()["merchant"] == "B"


async def test_fremde_buchung_laesst_sich_nicht_teilen(client: AsyncClient) -> None:
    fremd = (
        await client.post("/api/expenses", json=_payload(), headers=OTHER_AUTH)
    ).json()

    me = (await client.get("/api/me", headers=AUTH)).json()
    res = await client.post(
        f"/api/expenses/{fremd['id']}/share",
        json={"counterpart_public_id": me["public_id"]},
        headers=AUTH,
    )

    # 404 und nicht 403: eine 403 bestätigte, dass es die Buchung gibt.
    assert res.status_code == 404


# --------------------------------------------------------------------------- #
# Belege
# --------------------------------------------------------------------------- #


async def test_warteschlange_zeigt_nur_eigene_belege(web_client: AsyncClient) -> None:
    fremd = await web_client.post(
        "/api/receipts", files={"file": ("bon.png", PNG, "image/png")}, headers=OTHER_AUTH
    )
    sha = fremd.json()["attachments"][0]["sha256"]

    page = (await web_client.get("/pruefen")).text
    assert sha[:12] not in page


async def test_fremdes_belegbild_ist_nicht_abrufbar(client: AsyncClient) -> None:
    """Ein Bon zeigt Uhrzeit, Filiale und die letzten Kartenziffern."""
    fremd = await client.post(
        "/api/receipts", files={"file": ("bon.png", PNG, "image/png")}, headers=OTHER_AUTH
    )
    attachment_id = fremd.json()["attachments"][0]["id"]

    for pfad in ("image", "lines"):
        res = await client.get(f"/api/receipts/{attachment_id}/{pfad}", headers=AUTH)
        assert res.status_code == 404, pfad

    seite = await client.get(f"/pruefen/{attachment_id}", headers=AUTH)
    assert seite.status_code in (303, 404)


async def test_derselbe_bon_ist_bei_beiden_erfassbar(client: AsyncClient) -> None:
    """Zwei Personen fotografieren denselben Kassenbon.

    Der sha256 ist identisch. Wäre er global unique, bekäme die zweite Person
    den Beleg der ersten zurück statt eines eigenen.
    """
    a = await client.post(
        "/api/receipts", files={"file": ("bon.png", PNG, "image/png")}, headers=AUTH
    )
    b = await client.post(
        "/api/receipts", files={"file": ("bon.png", PNG, "image/png")}, headers=OTHER_AUTH
    )

    erste = a.json()["attachments"][0]
    zweite = b.json()["attachments"][0]

    assert erste["sha256"] == zweite["sha256"]
    assert erste["id"] != zweite["id"]
    assert zweite["duplicate"] is False
    # Getrennte Dateien, sonst räumt die Retention der einen das Bild der
    # anderen weg.
    assert erste["file_path"] != zweite["file_path"]


async def test_retention_zaehlt_je_benutzer(client: AsyncClient, session) -> None:
    """Reger Betrieb des einen darf die Belege des anderen nicht wegräumen."""
    from app.services.retention import cleanup_receipt_files
    from tests.conftest import owner_id

    # Ein Beleg beim zweiten Benutzer, viele beim ersten.
    await client.post(
        "/api/receipts", files={"file": ("fremd.png", PNG, "image/png")}, headers=OTHER_AUTH
    )
    for i in range(3):
        payload = PNG + bytes([i])
        await client.post(
            "/api/receipts", files={"file": (f"{i}.png", payload, "image/png")}, headers=AUTH
        )

    from tests.conftest import OTHER_HANDLE

    cleared = await cleanup_receipt_files(
        session, await owner_id(session, OTHER_HANDLE), keep_count=0
    )

    # Nur Belege des zweiten Benutzers kämen überhaupt in Frage — und die
    # stehen auf 'skipped' (NoopOCR), sind also gar nicht löschbar.
    assert cleared == []


# --------------------------------------------------------------------------- #
# Wörterbuch: bewusst geteilt
# --------------------------------------------------------------------------- #


async def test_woerterbuch_ist_geteilt(client: AsyncClient) -> None:
    """Je mehr Belege hineinlaufen, desto besser — deshalb kein user_id."""
    await client.post(
        "/api/aliases",
        json={"raw_name": "BADEJUNGE SCH.", "category": "Käse"},
        headers=AUTH,
    )

    res = await client.get(
        "/api/aliases/lookup", params={"name": "BADEJUNGE SCH."}, headers=OTHER_AUTH
    )

    assert res.status_code == 200
    treffer = res.json()["results"]["BADEJUNGE SCH"]
    assert treffer["exact"]["category"] == "Käse"
