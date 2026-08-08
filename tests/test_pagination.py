"""GET /api/expenses — Filter und Paginierung."""

from __future__ import annotations

from httpx import AsyncClient

from tests.conftest import AUTH


async def _create(client: AsyncClient, **overrides) -> dict:
    payload = {
        "merchant": "Rewe",
        "amount_cents": -1000,
        "payment_method": "girocard",
        **overrides,
    }
    response = await client.post("/api/expenses", json=payload, headers=AUTH)
    assert response.status_code in (200, 201), response.text
    return response.json()


async def _seed_days(client: AsyncClient, count: int) -> list[dict]:
    """count Buchungen, je einen Tag auseinander, aufsteigend im Datum."""
    return [
        await _create(
            client,
            booked_at=f"2026-01-{day:02d}T12:00:00+00:00",
            amount_cents=-100 * day,
        )
        for day in range(1, count + 1)
    ]


async def test_leere_liste(client: AsyncClient) -> None:
    body = (await client.get("/api/expenses", headers=AUTH)).json()
    assert body == {"items": [], "total": 0, "limit": 50, "offset": 0}


async def test_sortierung_neueste_zuerst(client: AsyncClient) -> None:
    await _seed_days(client, 3)
    body = (await client.get("/api/expenses", headers=AUTH)).json()
    dates = [item["booked_at"][:10] for item in body["items"]]
    assert dates == ["2026-01-03", "2026-01-02", "2026-01-01"]


async def test_total_ist_unabhaengig_von_limit(client: AsyncClient) -> None:
    await _seed_days(client, 5)
    body = (await client.get("/api/expenses?limit=2", headers=AUTH)).json()
    assert len(body["items"]) == 2
    assert body["total"] == 5  # Gesamtzahl, nicht Seitengröße
    assert body["limit"] == 2
    assert body["offset"] == 0


async def test_seiten_ueberschneiden_sich_nicht(client: AsyncClient) -> None:
    await _seed_days(client, 5)

    seen: list[str] = []
    for offset in (0, 2, 4):
        body = (await client.get(f"/api/expenses?limit=2&offset={offset}", headers=AUTH)).json()
        seen.extend(item["id"] for item in body["items"])

    assert len(seen) == 5
    assert len(set(seen)) == 5  # keine Dublette, keine Lücke


async def test_stabile_sortierung_bei_gleichem_zeitstempel(client: AsyncClient) -> None:
    """Ohne Tiebreaker könnte hier eine Zeile zwischen den Seiten verschwinden."""
    stamp = "2026-02-01T09:00:00+00:00"
    for _ in range(6):
        await _create(client, booked_at=stamp)

    seen: list[str] = []
    for offset in (0, 3):
        body = (await client.get(f"/api/expenses?limit=3&offset={offset}", headers=AUTH)).json()
        seen.extend(item["id"] for item in body["items"])

    assert len(set(seen)) == 6


async def test_offset_hinter_dem_ende(client: AsyncClient) -> None:
    await _seed_days(client, 3)
    body = (await client.get("/api/expenses?offset=99", headers=AUTH)).json()
    assert body["items"] == []
    assert body["total"] == 3


async def test_filter_status(client: AsyncClient) -> None:
    await _seed_days(client, 3)
    body = (await client.get("/api/expenses?status=confirmed", headers=AUTH)).json()
    assert body["total"] == 3

    body = (await client.get("/api/expenses?status=storniert", headers=AUTH)).json()
    assert body["total"] == 0


async def test_filter_source(client: AsyncClient) -> None:
    await _seed_days(client, 2)
    assert (await client.get("/api/expenses?source=manual", headers=AUTH)).json()["total"] == 2
    assert (await client.get("/api/expenses?source=dkb", headers=AUTH)).json()["total"] == 0


async def test_filter_zeitraum_ist_inklusiv(client: AsyncClient) -> None:
    await _seed_days(client, 5)  # 01.01. bis 05.01., jeweils 12:00 UTC

    # Grenzen exakt auf die Zeitstempel der Randbuchungen gelegt — nur so
    # prüft der Test wirklich >= und <= statt > und <.
    body = (
        await client.get(
            "/api/expenses?from=2026-01-02T12:00:00%2B00:00&to=2026-01-04T12:00:00%2B00:00",
            headers=AUTH,
        )
    ).json()

    # Grenzen zählen mit: 02., 03., 04.
    assert body["total"] == 3
    assert [item["booked_at"][:10] for item in body["items"]] == [
        "2026-01-04",
        "2026-01-03",
        "2026-01-02",
    ]


async def test_filter_from_alleine(client: AsyncClient) -> None:
    await _seed_days(client, 5)
    body = (await client.get("/api/expenses?from=2026-01-04T00:00:00%2B00:00", headers=AUTH)).json()
    assert body["total"] == 2


async def test_limit_grenzen(client: AsyncClient) -> None:
    assert (await client.get("/api/expenses?limit=0", headers=AUTH)).status_code == 422
    assert (await client.get("/api/expenses?limit=201", headers=AUTH)).status_code == 422
    assert (await client.get("/api/expenses?offset=-1", headers=AUTH)).status_code == 422
    assert (await client.get("/api/expenses?limit=200", headers=AUTH)).status_code == 200
