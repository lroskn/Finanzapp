"""Auth: /api ist zu, / und /health sind offen."""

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


async def test_startseite_ist_offen(client: AsyncClient) -> None:
    response = await client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]


async def test_erfassungsseite_ist_offen(client: AsyncClient) -> None:
    response = await client.get("/neu")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]


async def test_erfassungsseite_enthaelt_keinen_token(client: AsyncClient) -> None:
    """Das Formular ist offen, der Token darf trotzdem nicht mitgeliefert werden.

    Die Seite ist ein Client der API — den Token bringt der Browser mit, der
    Server backt ihn nirgends ins HTML.
    """
    response = await client.get("/neu")
    assert API_TOKEN not in response.text
