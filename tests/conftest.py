"""Test-Setup.

Die Tests laufen gegen eine **echte** Postgres-Datenbank, nicht gegen SQLite:
JSONB, TIMESTAMPTZ und das Verhalten von NULL in Unique-Constraints sind
genau die Dinge, auf denen dieses Datenmodell aufbaut. Ein SQLite-Ersatz würde
grün melden und in Produktion trotzdem brechen.

Das Schema wird per ``alembic upgrade head`` aufgebaut, nicht per
``create_all`` — so wird die Migration bei jedem Testlauf mitgeprüft.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import tempfile
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
from sqlalchemy.engine import make_url

REPO_ROOT = Path(__file__).resolve().parent.parent


def _test_database_url() -> str:
    """Test-DSN: aus TEST_DATABASE_URL, sonst DATABASE_URL mit _test-Suffix."""
    explicit = os.environ.get("TEST_DATABASE_URL")
    if explicit:
        return explicit

    base = os.environ.get(
        "DATABASE_URL", "postgresql+asyncpg://finance:finance@db:5432/finance"
    )
    url = make_url(base)
    # render_as_string(hide_password=False), nicht str(): str() ersetzt das
    # Passwort durch "***" und der Verbindungsversuch scheitert dann mit einem
    # Auth-Fehler, der wie ein falsch gesetztes .env aussieht.
    return url.set(database=f"{url.database}_test").render_as_string(hide_password=False)


# Muss vor dem ersten App-Import stehen: get_settings() liest die Umgebung
# genau einmal und wird danach gecached.
TEST_DB_URL = _test_database_url()
TEST_DATA_DIR = tempfile.mkdtemp(prefix="finance-tests-")

os.environ["DATABASE_URL"] = TEST_DB_URL
os.environ["DATA_DIR"] = TEST_DATA_DIR
os.environ["API_TOKEN"] = "test-token-abc123"
os.environ["LOG_LEVEL"] = "WARNING"
os.environ["RECEIPT_KEEP_COUNT"] = "10"
# OCR aus. Die BackgroundTasks laufen in den Tests tatsächlich mit — mit
# gesetzter OCR_URL schickte jeder Testupload sein Bild an den echten
# docTR-Dienst: rund 2,5 s pro Beleg, und das Ergebnis hinge an einem Container,
# der beim Testen gar nicht laufen muss. Deshalb hier leer, unabhängig davon,
# was in .env steht. Wer die HTTP-Engine prüfen will, baut sie direkt —
# siehe tests/test_ocr_http.py.
os.environ["OCR_URL"] = ""
# Klassifizierung aus, aus demselben Grund und mit mehr Nachdruck: mit einem
# Schlüssel in .env würde jeder Testlauf echte, kostenpflichtige API-Aufrufe
# absetzen. Tests gegen den Klassifizierer bauen ihn sich selbst — siehe
# tests/test_classify.py.
os.environ["ANTHROPIC_API_KEY"] = ""

from app.config import get_settings  # noqa: E402
from app.db.session import dispose_engine, get_sessionmaker  # noqa: E402

# Der Token des Testbenutzers. Er heißt weiter API_TOKEN und hat weiter
# denselben Wert — seit der Mehrbenutzer-Umstellung gehört er aber einem
# Benutzer und nicht mehr der Anwendung. Dass die Konstante bleibt, ist
# Absicht: sonst müssten 200 Testaufrufe angefasst werden, um dieselbe Sache
# zu prüfen.
API_TOKEN = os.environ["API_TOKEN"]
AUTH = {"Authorization": f"Bearer {API_TOKEN}"}

# Zweiter Benutzer, für alles, was die Trennung prüft. Der Wert muss sich in
# den **ersten acht Zeichen** von API_TOKEN unterscheiden: danach wird der
# Sucheinstieg indiziert (users.api_token_prefix, unique), und zwei Token mit
# gleichem Präfix ließen sich gar nicht erst anlegen.
OTHER_TOKEN = "zweiter-token-xyz789"
OTHER_AUTH = {"Authorization": f"Bearer {OTHER_TOKEN}"}

TEST_HANDLE = "testuser"
OTHER_HANDLE = "andere"


async def _recreate_database() -> None:
    import asyncpg

    url = make_url(TEST_DB_URL)
    assert url.database, "Test-DSN ohne Datenbanknamen"

    conn = await asyncpg.connect(
        host=url.host,
        port=url.port or 5432,
        user=url.username,
        password=url.password,
        database="postgres",
    )
    try:
        # WITH (FORCE) trennt offene Verbindungen — sonst blockiert eine
        # vergessene psql-Sitzung den ganzen Testlauf.
        await conn.execute(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)')
        await conn.execute(f'CREATE DATABASE "{url.database}"')
    finally:
        await conn.close()


@pytest.fixture(scope="session", autouse=True)
def database() -> Iterator[None]:
    """Frische Test-DB pro Testlauf, Schema per Alembic."""
    asyncio.run(_recreate_database())

    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=REPO_ROOT,
        env={**os.environ, "DATABASE_URL": TEST_DB_URL},
        check=True,
        capture_output=True,
    )

    get_settings().receipts_dir.mkdir(parents=True, exist_ok=True)

    yield

    asyncio.run(dispose_engine())


@pytest.fixture(autouse=True)
async def clean_tables(database: None) -> AsyncIterator[None]:
    """Leert die Tabellen vor jedem Test. Reihenfolge egal dank CASCADE.

    Danach wird die Engine verworfen. Jeder Test bekommt von pytest-asyncio
    einen eigenen Event-Loop; eine über Testgrenzen hinweg wiederverwendete
    Engine hielte asyncpg-Verbindungen, die an einen bereits geschlossenen
    Loop gebunden sind — das äußert sich als "attached to a different loop"
    in irgendeinem späteren, völlig unbeteiligten Test.
    """
    from sqlalchemy import text

    from app.services import users as user_service

    async with get_sessionmaker()() as session:
        await session.execute(
            text(
                "TRUNCATE transactions, line_items, attachments, product_aliases, "
                "users, user_sessions, expense_shares RESTART IDENTITY CASCADE"
            )
        )
        await session.commit()

        # Die beiden Testbenutzer gleich mit anlegen. Bewusst **ohne**
        # Passwort: das spart pro Test zwei scrypt-Durchläufe à ~16 MB, und
        # für die Bearer-Auth braucht es keins. Wer eine Anmeldung prüft,
        # setzt sich in seinem Test selbst eines.
        await user_service.create_user(session, TEST_HANDLE, api_token=API_TOKEN)
        await user_service.create_user(session, OTHER_HANDLE, api_token=OTHER_TOKEN)

    yield

    await dispose_engine()


@pytest.fixture
async def session() -> AsyncIterator:
    """Direkter DB-Zugriff für Tests, die an der API vorbei prüfen wollen."""
    async with get_sessionmaker()() as s:
        yield s


@pytest.fixture
async def client() -> AsyncIterator:
    """HTTP-Client gegen die ASGI-App, ohne echten Netzwerk-Port.

    Wichtig: Starlette führt BackgroundTasks auch über diesen Transport aus —
    OCR-Stub und Retention laufen in den Tests also tatsächlich.
    """
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as c:
        yield c


@pytest.fixture
def data_dir() -> Path:
    return Path(TEST_DATA_DIR)


async def owner_id(session, handle: str = TEST_HANDLE):
    """Die ID eines Testbenutzers, für Helfer die direkt in die DB schreiben.

    Heißt bewusst nicht ``test_user_id``: pytest sammelt jede Funktion mit
    ``test_``-Präfix als Testfall ein, und importiert wäre sie das in jedem
    Modul noch einmal.

    Keine Fixture, sondern eine Funktion: die Helfer in den Testmodulen bauen
    ihre Objekte selbst und brauchen den Wert mitten im Aufruf, nicht als
    Parameter durch drei Ebenen.
    """
    from app.services import users as user_service

    user = await user_service.by_handle(session, handle)
    assert user is not None, f"Testbenutzer {handle!r} fehlt — clean_tables kaputt?"
    return user.id


@pytest.fixture
async def user(session):
    """Der Benutzer, dem ``AUTH`` gehört."""
    from app.services import users as user_service

    return await user_service.by_handle(session, TEST_HANDLE)


@pytest.fixture
async def web_client(client):
    """Client mit gültigem Sitzungscookie — für die HTML-Seiten.

    Die Sitzung wird direkt über den Service angelegt statt über
    ``POST /api/auth/login``: der Login bräuchte ein Passwort, und dessen
    scrypt-Hash kostet pro Test rund 100 ms, ohne hier etwas zu prüfen.
    Der Anmeldeweg selbst hat eigene Tests in ``test_sessions.py``.
    """
    from app.services import sessions as session_service
    from app.services import users as user_service

    async with get_sessionmaker()() as s:
        user = await user_service.by_handle(s, TEST_HANDLE)
        raw = await session_service.create(s, user, user_agent="pytest")

    client.cookies.set(session_service.COOKIE_NAME, raw)
    return client


@pytest.fixture
async def other_user(session):
    """Ein zweiter Benutzer — für alles, was die Datentrennung prüft."""
    from app.services import users as user_service

    return await user_service.by_handle(session, OTHER_HANDLE)
