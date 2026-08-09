"""Anmeldung, Sitzungen und das eigene Konto.

Die Tests hier hashen echte Passwörter (scrypt, ~16 MB pro Durchlauf). Das ist
langsam und deshalb bewusst auf diese Datei begrenzt: alle anderen Tests
arbeiten mit dem Bearer-Token, der ohne Hashing auskommt.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.services import sessions as session_service
from app.services import users as user_service
from tests.conftest import API_TOKEN, AUTH, OTHER_AUTH, TEST_HANDLE

PASSWORT = "korrekt-pferd-batterie"


@pytest.fixture
async def angemeldet(session, client: AsyncClient) -> AsyncClient:
    """Client, der sich über den echten Login-Endpunkt angemeldet hat."""
    user = await user_service.by_handle(session, TEST_HANDLE)
    await user_service.set_password(session, user, PASSWORT)

    res = await client.post(
        "/api/auth/login", json={"handle": TEST_HANDLE, "password": PASSWORT}
    )
    assert res.status_code == 200, res.text
    return client


# --------------------------------------------------------------------------- #
# Passwörter
# --------------------------------------------------------------------------- #


def test_hash_ist_gesalzen_und_selbstbeschreibend() -> None:
    a = user_service.hash_password("geheim")
    b = user_service.hash_password("geheim")

    # Zweimal dasselbe Passwort, zwei verschiedene Hashes — sonst verrät ein
    # Blick in die Tabelle, wer dasselbe Passwort benutzt.
    assert a != b
    assert a.startswith("scrypt$")
    assert user_service.verify_password("geheim", a)
    assert not user_service.verify_password("Geheim", a)


def test_unbenutzbarer_hash_passt_auf_nichts() -> None:
    """Der Zustand, in dem die Migration den übernommenen Bestand hinterlässt."""
    assert not user_service.verify_password("", "!")
    assert not user_service.verify_password("irgendwas", "!")


def test_kaputter_hash_ist_ein_fehlversuch_kein_absturz() -> None:
    assert not user_service.verify_password("x", "scrypt$kaputt")
    assert not user_service.verify_password("x", "")


# --------------------------------------------------------------------------- #
# Anmelden
# --------------------------------------------------------------------------- #


async def test_login_setzt_ein_httponly_cookie(session, client: AsyncClient) -> None:
    user = await user_service.by_handle(session, TEST_HANDLE)
    await user_service.set_password(session, user, PASSWORT)

    res = await client.post(
        "/api/auth/login", json={"handle": TEST_HANDLE, "password": PASSWORT}
    )

    assert res.status_code == 200
    cookie = res.headers["set-cookie"]
    assert session_service.COOKIE_NAME in cookie
    # HttpOnly hält das Cookie aus dem JS heraus, SameSite=Lax ist der
    # CSRF-Schutz für alles, was nicht GET ist.
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie.replace("samesite", "SameSite")


async def test_login_mit_falschem_passwort_401(session, client: AsyncClient) -> None:
    user = await user_service.by_handle(session, TEST_HANDLE)
    await user_service.set_password(session, user, PASSWORT)

    res = await client.post(
        "/api/auth/login", json={"handle": TEST_HANDLE, "password": "daneben"}
    )
    assert res.status_code == 401
    assert session_service.COOKIE_NAME not in res.headers.get("set-cookie", "")


async def test_login_verraet_nicht_ob_es_den_namen_gibt(client: AsyncClient) -> None:
    unbekannt = await client.post(
        "/api/auth/login", json={"handle": "gibtesnicht", "password": "x"}
    )
    assert unbekannt.status_code == 401
    assert "passwort" in unbekannt.json()["detail"].lower()


async def test_konto_ohne_passwort_kann_sich_nicht_anmelden(client: AsyncClient) -> None:
    """Der Bearer-Token gilt trotzdem — das sind zwei verschiedene Ausweise."""
    res = await client.post("/api/auth/login", json={"handle": TEST_HANDLE, "password": ""})
    assert res.status_code == 422  # leeres Passwort scheitert schon am Schema

    api = await client.get("/api/expenses", headers=AUTH)
    assert api.status_code == 200


async def test_sitzung_oeffnet_die_api_ohne_token(angemeldet: AsyncClient) -> None:
    """Der Browser braucht keinen Token mehr — das Cookie reicht."""
    res = await angemeldet.get("/api/expenses")
    assert res.status_code == 200


async def test_abmelden_beendet_die_sitzung(angemeldet: AsyncClient) -> None:
    assert (await angemeldet.get("/api/expenses")).status_code == 200

    res = await angemeldet.post("/api/auth/logout")
    assert res.status_code == 204

    # Das Cookie ist weg; der Client schickt nichts mehr mit.
    assert (await angemeldet.get("/api/expenses")).status_code == 401


async def test_abmelden_wirkt_serverseitig(session, client: AsyncClient) -> None:
    """Auch ein Client, der das Cookie behält, kommt nach dem Abmelden nicht mehr rein.

    Genau das kann ein signiertes, zustandsloses Token nicht — deshalb liegen
    die Sitzungen in der Datenbank.
    """
    user = await user_service.by_handle(session, TEST_HANDLE)
    raw = await session_service.create(session, user)

    client.cookies.set(session_service.COOKIE_NAME, raw)
    assert (await client.get("/api/expenses")).status_code == 200

    await session_service.revoke(session, raw)

    client.cookies.set(session_service.COOKIE_NAME, raw)
    assert (await client.get("/api/expenses")).status_code == 401


async def test_logout_all_verschont_die_eigene_sitzung(
    session, client: AsyncClient
) -> None:
    user = await user_service.by_handle(session, TEST_HANDLE)
    hier = await session_service.create(session, user, user_agent="hier")
    woanders = await session_service.create(session, user, user_agent="woanders")

    client.cookies.set(session_service.COOKIE_NAME, hier)
    res = await client.post("/api/auth/logout-all")
    assert res.status_code == 204

    # Die eigene lebt weiter …
    assert (await client.get("/api/expenses")).status_code == 200
    # … die andere nicht.
    assert await session_service.resolve(session, woanders) is None


async def test_abgelaufene_sitzung_gilt_nicht(session, client: AsyncClient) -> None:
    from datetime import timedelta

    from sqlalchemy import select

    from app.db.base import utcnow
    from app.models.user import UserSession

    user = await user_service.by_handle(session, TEST_HANDLE)
    raw = await session_service.create(session, user)

    row = await session.scalar(
        select(UserSession).where(UserSession.user_id == user.id)
    )
    row.expires_at = utcnow() - timedelta(seconds=1)
    await session.commit()

    assert await session_service.resolve(session, raw) is None


# --------------------------------------------------------------------------- #
# Bearer-Token
# --------------------------------------------------------------------------- #


async def test_token_gehoert_genau_einem_benutzer(client: AsyncClient) -> None:
    meins = await client.get("/api/me", headers=AUTH)
    anderes = await client.get("/api/me", headers=OTHER_AUTH)

    assert meins.json()["handle"] != anderes.json()["handle"]
    assert meins.json()["api_token"] == API_TOKEN


async def test_falscher_token_faellt_nicht_auf_die_sitzung_zurueck(
    angemeldet: AsyncClient,
) -> None:
    """Ein kaputter Shortcut soll wie ein kaputter Shortcut aussehen.

    Ohne diese Regel liefe er weiter, solange man nebenbei im selben Browser
    angemeldet ist — und fiele erst auf, wenn man es nicht ist.
    """
    res = await angemeldet.get("/api/expenses", headers={"Authorization": "Bearer falsch"})
    assert res.status_code == 401


async def test_token_erneuern_entwertet_den_alten(client: AsyncClient) -> None:
    neu = await client.post("/api/me/token", headers=AUTH)
    assert neu.status_code == 200
    token = neu.json()["api_token"]
    assert token != API_TOKEN

    assert (await client.get("/api/expenses", headers=AUTH)).status_code == 401
    assert (
        await client.get("/api/expenses", headers={"Authorization": f"Bearer {token}"})
    ).status_code == 200


async def test_token_erneuern_laesst_die_sitzung_leben(angemeldet: AsyncClient) -> None:
    """Zwei Ausweise, zwei Entscheidungen — der eine kippt den anderen nicht."""
    assert (await angemeldet.post("/api/me/token")).status_code == 200
    assert (await angemeldet.get("/api/expenses")).status_code == 200


# --------------------------------------------------------------------------- #
# Konto
# --------------------------------------------------------------------------- #


async def test_me_zeigt_id_und_token(client: AsyncClient) -> None:
    body = (await client.get("/api/me", headers=AUTH)).json()

    assert body["api_token"] == API_TOKEN
    assert len(body["public_id"]) == user_service.PUBLIC_ID_LEN
    # Keine Zeichen, die sich beim Abtippen verwechseln lassen.
    assert set(body["public_id"]) <= set(user_service.PUBLIC_ID_ALPHABET)


async def test_passwort_aendern_braucht_das_alte(session, client: AsyncClient) -> None:
    user = await user_service.by_handle(session, TEST_HANDLE)
    await user_service.set_password(session, user, PASSWORT)

    falsch = await client.post(
        "/api/me/password",
        headers=AUTH,
        json={"current_password": "daneben", "new_password": "neues-passwort"},
    )
    assert falsch.status_code == 403

    richtig = await client.post(
        "/api/me/password",
        headers=AUTH,
        json={"current_password": PASSWORT, "new_password": "neues-passwort"},
    )
    assert richtig.status_code == 204

    await session.refresh(user)
    assert user_service.verify_password("neues-passwort", user.password_hash)


async def test_benutzer_id_ist_kollisionsfrei_und_wird_normalisiert(session) -> None:
    user = await user_service.by_handle(session, TEST_HANDLE)

    # Klein eingetippt und mit Bindestrich getrennt findet dieselbe Person.
    verstreut = f" {user.public_id.lower()[:2]}-{user.public_id.lower()[2:]} "
    assert (await user_service.by_public_id(session, verstreut)).id == user.id
