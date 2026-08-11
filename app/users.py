"""Benutzerverwaltung auf der Kommandozeile.

    docker compose exec api python -m app.users add lucas
    docker compose exec api python -m app.users list
    docker compose exec api python -m app.users passwd lucas
    docker compose exec api python -m app.users token lucas --rotate

Bewusst keine Registrierungsseite. Die App hört auf ``BIND_ADDR=0.0.0.0`` und
hängt damit auf diesem Host am ganzen LAN, nicht nur am Tailnet — ein offenes
Anmeldeformular wäre dort ein offenes Anmeldeformular fürs LAN. Konten legt
an, wer auf die Maschine kommt.

Passwörter werden **nicht** als Argument entgegengenommen, sondern abgefragt:
alles in der Kommandozeile landet in der Shell-Historie und in ``ps``.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import secrets
import string
import sys

from app import i18n
from app.db.session import dispose_engine, get_sessionmaker
from app.models.user import UNUSABLE_PASSWORD
from app.services import users as service

# Erzeugte Passwörter: gut vorlesbar, keine Sonderzeichen, die auf einer
# iPhone-Tastatur drei Umschaltungen kosten. Die Länge trägt die Entropie.
_PASSWORD_ALPHABET = string.ascii_lowercase + string.digits
_PASSWORD_GROUPS = 4
_PASSWORD_GROUP_LEN = 4


def generate_password() -> str:
    groups = (
        "".join(secrets.choice(_PASSWORD_ALPHABET) for _ in range(_PASSWORD_GROUP_LEN))
        for _ in range(_PASSWORD_GROUPS)
    )
    return "-".join(groups)


def _prompt_password(confirm: bool = True) -> str:
    """Fragt zweimal und vergleicht. Leer heißt: eines erzeugen."""
    first = getpass.getpass("Passwort (leer = eines erzeugen): ")
    if not first:
        generated = generate_password()
        print(f"  Erzeugtes Passwort: {generated}")
        return generated

    if confirm:
        again = getpass.getpass("Passwort wiederholen: ")
        if first != again:
            sys.exit("Die Passwörter stimmen nicht überein.")
    return first


async def cmd_add(args: argparse.Namespace) -> int:
    async with get_sessionmaker()() as session:
        if await service.by_handle(session, args.handle) is not None:
            print(f"Benutzer {args.handle!r} gibt es schon.", file=sys.stderr)
            return 1

        password = _prompt_password()
        user = await service.create_user(
            session,
            args.handle,
            password=password,
            display_name=args.name,
            language=args.language,
        )

        print()
        print(f"  Benutzer:    {user.handle}")
        print(f"  Anzeigename: {user.display_name}")
        print(f"  Sprache:     {user.language}   (umstellbar unter /einstellungen)")
        print(f"  Benutzer-ID: {user.public_id}   (zum Teilen weitergeben)")
        print(f"  API-Token:   {user.api_token}")
        print()
        print("  Der Token ist auch später unter /einstellungen einsehbar.")
    return 0


async def cmd_list(_: argparse.Namespace) -> int:
    async with get_sessionmaker()() as session:
        users = await service.all_users(session)

    if not users:
        print("Noch keine Benutzer. Anlegen mit: python -m app.users add <name>")
        return 0

    width = max(len(u.handle) for u in users)
    for u in users:
        flag = "" if u.password_hash != UNUSABLE_PASSWORD else "  (kein Passwort gesetzt)"
        print(f"{u.handle:<{width}}  {u.public_id}{flag}")
    return 0


async def cmd_passwd(args: argparse.Namespace) -> int:
    async with get_sessionmaker()() as session:
        user = await service.by_handle(session, args.handle)
        if user is None:
            print(f"Kein Benutzer {args.handle!r}.", file=sys.stderr)
            return 1

        password = _prompt_password()
        await service.set_password(session, user, password)
        print(f"Passwort für {user.handle} gesetzt.")
    return 0


async def cmd_token(args: argparse.Namespace) -> int:
    async with get_sessionmaker()() as session:
        user = await service.by_handle(session, args.handle)
        if user is None:
            print(f"Kein Benutzer {args.handle!r}.", file=sys.stderr)
            return 1

        if args.rotate:
            token = await service.rotate_token(session, user)
            print(f"Neuer Token für {user.handle}: {token}")
            print("Der alte gilt ab sofort nicht mehr — Shortcuts neu befüllen.")
        else:
            print(user.api_token)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.users", description="Benutzer der Finanz-App verwalten"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    add = sub.add_parser("add", help="Benutzer anlegen")
    add.add_argument("handle", help="Anmeldename, klein")
    add.add_argument("--name", help="Anzeigename, sonst wie der Anmeldename")
    add.add_argument(
        "--language",
        "--sprache",
        choices=i18n.LANGUAGES,
        default=i18n.DEFAULT_LANGUAGE,
        help="Oberflächensprache des Kontos (Default: de)",
    )
    add.set_defaults(func=cmd_add)

    lst = sub.add_parser("list", help="Benutzer auflisten")
    lst.set_defaults(func=cmd_list)

    pw = sub.add_parser("passwd", help="Passwort setzen")
    pw.add_argument("handle")
    pw.set_defaults(func=cmd_passwd)

    tok = sub.add_parser("token", help="API-Token anzeigen oder erneuern")
    tok.add_argument("handle")
    tok.add_argument("--rotate", action="store_true", help="Neuen Token erzeugen")
    tok.set_defaults(func=cmd_token)

    return parser


async def _run(args: argparse.Namespace) -> int:
    try:
        return await args.func(args)
    finally:
        # Sonst meckert asyncpg beim Beenden über offene Verbindungen.
        await dispose_engine()


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return asyncio.run(_run(args))
    except (KeyboardInterrupt, EOFError):
        print()
        return 130
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
