"""POST /api/expenses — Idempotenz und Cent-Behandlung."""

from __future__ import annotations

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction
from tests.conftest import AUTH

PAYLOAD = {
    "merchant": "Rewe",
    "amount_cents": -1999,
    "payment_method": "girocard",
    "category": "Lebensmittel",
}


async def _count(session: AsyncSession) -> int:
    return int(await session.scalar(select(func.count()).select_from(Transaction)) or 0)


async def test_anlegen_gibt_201_und_vollstaendige_buchung(client: AsyncClient) -> None:
    response = await client.post("/api/expenses", json=PAYLOAD, headers=AUTH)

    assert response.status_code == 201
    body = response.json()
    assert body["amount_cents"] == -1999
    assert body["merchant"] == "Rewe"
    assert body["currency"] == "EUR"
    assert body["source"] == "manual"
    assert body["status"] == "confirmed"
    assert body["external_id"] is None
    assert body["id"]
    assert body["booked_at"]


async def test_booked_at_default_ist_jetzt(client: AsyncClient) -> None:
    response = await client.post("/api/expenses", json=PAYLOAD, headers=AUTH)
    body = response.json()
    # Aware, nicht naiv — sonst wäre der Wert je nach Serverzeitzone falsch.
    assert body["booked_at"].endswith(("Z", "+00:00"))


async def test_booked_at_wird_nach_utc_normalisiert(client: AsyncClient) -> None:
    payload = {**PAYLOAD, "booked_at": "2026-03-15T14:30:00+02:00"}
    response = await client.post("/api/expenses", json=payload, headers=AUTH)
    assert response.status_code == 201
    # 14:30 in +02:00 ist 12:30 UTC.
    assert response.json()["booked_at"].startswith("2026-03-15T12:30:00")


async def test_idempotency_key_legt_nur_einmal_an(
    client: AsyncClient, session: AsyncSession
) -> None:
    headers = {**AUTH, "Idempotency-Key": "bon-2026-03-15-001"}

    first = await client.post("/api/expenses", json=PAYLOAD, headers=headers)
    assert first.status_code == 201
    assert first.json()["external_id"] == "bon-2026-03-15-001"
    assert first.json()["source"] == "manual"

    second = await client.post("/api/expenses", json=PAYLOAD, headers=headers)
    # 200 statt 201: es wurde nichts angelegt, nur zurückgegeben.
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]

    assert await _count(session) == 1


async def test_wiederholung_ignoriert_abweichenden_body(
    client: AsyncClient, session: AsyncSession
) -> None:
    """Der Key entscheidet, nicht der Inhalt.

    Ein Retry mit leicht anderem Body ist typischerweise derselbe Vorgang aus
    einer wackeligen Verbindung — er darf keine zweite Buchung erzeugen.
    """
    headers = {**AUTH, "Idempotency-Key": "gleicher-key"}

    first = await client.post("/api/expenses", json=PAYLOAD, headers=headers)
    second = await client.post(
        "/api/expenses", json={**PAYLOAD, "amount_cents": -9999}, headers=headers
    )

    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]
    assert second.json()["amount_cents"] == -1999  # der ursprüngliche Wert
    assert await _count(session) == 1


async def test_ohne_key_sind_doppelte_erlaubt(
    client: AsyncClient, session: AsyncSession
) -> None:
    """external_id bleibt NULL, und NULL kollidiert in Postgres nicht mit sich
    selbst — zweimal dasselbe einkaufen muss möglich sein."""
    first = await client.post("/api/expenses", json=PAYLOAD, headers=AUTH)
    second = await client.post("/api/expenses", json=PAYLOAD, headers=AUTH)

    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["id"] != second.json()["id"]
    assert await _count(session) == 2


async def test_verschiedene_keys_sind_verschiedene_buchungen(
    client: AsyncClient, session: AsyncSession
) -> None:
    await client.post("/api/expenses", json=PAYLOAD, headers={**AUTH, "Idempotency-Key": "a"})
    await client.post("/api/expenses", json=PAYLOAD, headers={**AUTH, "Idempotency-Key": "b"})
    assert await _count(session) == 2


async def test_line_items_werden_gespeichert(client: AsyncClient) -> None:
    payload = {
        **PAYLOAD,
        "amount_cents": -824,
        "line_items": [
            {"name": "Milch", "qty": "2", "unit_price_cents": 129, "total_cents": 258},
            {"name": "Äpfel", "qty": "0.375", "unit_price_cents": 599},
        ],
    }
    response = await client.post("/api/expenses", json=payload, headers=AUTH)

    assert response.status_code == 201
    items = response.json()["line_items"]
    assert len(items) == 2
    assert items[0]["name"] == "Milch"
    assert items[0]["position"] == 0
    # Fehlt total_cents, wird es aus qty × unit_price kaufmännisch gerundet:
    # 0.375 × 599 = 224.625 -> 225
    assert items[1]["total_cents"] == 225
    assert items[1]["position"] == 1


async def test_betrag_bleibt_exakter_integer(client: AsyncClient) -> None:
    """Kein Float-Zwischenschritt: der Wert kommt bitgenau zurück."""
    krumm = -1234567891
    response = await client.post(
        "/api/expenses", json={**PAYLOAD, "amount_cents": krumm}, headers=AUTH
    )
    assert response.json()["amount_cents"] == krumm


async def test_float_betrag_wird_abgelehnt(client: AsyncClient) -> None:
    response = await client.post(
        "/api/expenses", json={**PAYLOAD, "amount_cents": 19.99}, headers=AUTH
    )
    assert response.status_code == 422


async def test_pflichtfelder_fehlen_422(client: AsyncClient) -> None:
    response = await client.post("/api/expenses", json={"amount_cents": -100}, headers=AUTH)
    assert response.status_code == 422
