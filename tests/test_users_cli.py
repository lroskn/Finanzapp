"""Die Kommandozeile, mit der Konten entstehen.

Sie ist der einzige Weg, einen Benutzer anzulegen — es gibt bewusst keine
Registrierungsseite (siehe Modulkopf von ``app/users.py``). Damit ist sie
Teil des Auth-Pfads und nicht nur Bequemlichkeit.
"""

from __future__ import annotations

import app.users as cli
from app.models.user import UNUSABLE_PASSWORD
from app.services import users as user_service
from app.users import build_parser
from tests.conftest import TEST_HANDLE


async def _run(*argv: str) -> int:
    """Ein CLI-Kommando ausführen, ohne ``main()``.

    ``main()`` ruft ``asyncio.run()`` und schließt danach die Engine — beides
    geht innerhalb eines laufenden Testloops nicht. Über den Parser zu gehen
    prüft trotzdem die Argumente mit; nur die äußere Schale bleibt außen vor.
    """
    args = build_parser().parse_args(list(argv))
    return await args.func(args)


def test_erzeugtes_passwort_ist_vorlesbar() -> None:
    """Gruppen mit Bindestrich, keine Sonderzeichen — es wird abgetippt."""
    password = cli.generate_password()

    assert len(password.split("-")) == cli._PASSWORD_GROUPS
    assert password.replace("-", "").isalnum()
    assert cli.generate_password() != password


async def test_add_legt_benutzer_mit_id_und_token_an(session, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli, "_prompt_password", lambda confirm=True: "geheim-genug")

    assert await _run("add", "Neue-Person") == 0

    # Der Anmeldename wird kleingeschrieben — sonst wären "Lucas" und "lucas"
    # zwei Konten.
    user = await user_service.by_handle(session, "neue-person")
    assert user is not None
    assert len(user.public_id) == user_service.PUBLIC_ID_LEN
    assert user_service.verify_password("geheim-genug", user.password_hash)

    ausgabe = capsys.readouterr().out
    assert user.public_id in ausgabe
    assert user.api_token in ausgabe


async def test_add_lehnt_doppelte_namen_ab(monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli, "_prompt_password", lambda confirm=True: "egal")

    assert await _run("add", TEST_HANDLE) == 1
    assert "gibt es schon" in capsys.readouterr().err


async def test_passwd_macht_ein_konto_anmeldbar(session, monkeypatch) -> None:
    """Der Zustand, in dem die Migration den übernommenen Bestand hinterlässt."""
    user = await user_service.by_handle(session, TEST_HANDLE)
    assert user.password_hash == UNUSABLE_PASSWORD

    monkeypatch.setattr(cli, "_prompt_password", lambda confirm=True: "neues-passwort")
    assert await _run("passwd", TEST_HANDLE) == 0

    await session.refresh(user)
    assert await user_service.authenticate(session, TEST_HANDLE, "neues-passwort") is not None


async def test_token_rotate_entwertet_den_alten(session, capsys) -> None:
    user = await user_service.by_handle(session, TEST_HANDLE)
    alt = user.api_token

    assert await _run("token", TEST_HANDLE, "--rotate") == 0

    await session.refresh(user)
    assert user.api_token != alt
    assert user.api_token in capsys.readouterr().out
    assert await user_service.by_api_token(session, alt) is None


async def test_unbekannter_benutzer_ist_ein_fehler(capsys) -> None:
    assert await _run("token", "gibtesnicht") == 1
    assert "Kein Benutzer" in capsys.readouterr().err
