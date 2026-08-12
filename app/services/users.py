"""Benutzer: anlegen, anmelden, Token.

Passwörter werden mit ``hashlib.scrypt`` aus der Standardbibliothek gehasht.
Kein argon2, kein bcrypt — nicht aus Prinzip, sondern weil beides ein weiteres
Paket im Image bedeutet und auf diesem Host die **Platte** der Engpass ist
(siehe CLAUDE.md, „Maschine"). scrypt ist speicherhart, seit Python 3.6 dabei
und für ein Haushaltskonto hinter Tailscale reichlich.

Das Hash-Format ist selbstbeschreibend:

    scrypt$<n>$<r>$<p>$<salt-hex>$<hash-hex>

Damit lassen sich die Parameter später erhöhen, ohne dass alte Hashes
unlesbar werden — ``verify_password`` liest sie aus der Zeile, statt sie zu
kennen.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
import unicodedata
import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import i18n
from app.db.base import utcnow
from app.models.user import UNUSABLE_PASSWORD, User
from app.services import themes, timezones

log = logging.getLogger(__name__)

# ~16 MB Speicher pro Hash. Auf vier Kernen ohne SMT ist das spürbar, aber ein
# Login passiert selten; ein Bearer-Token-Request rührt scrypt gar nicht an.
SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32
SALT_BYTES = 16

# Ohne 0/O und ohne 1/I/L. Die ID wird vorgelesen und abgetippt, und genau
# dort passieren diese Verwechslungen.
PUBLIC_ID_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
PUBLIC_ID_LEN = 5

# 31^5 ≈ 28,6 Mio. Für einen Haushalt absurd viel; die Länge ist nach
# Abtippbarkeit gewählt, nicht nach Entropie. Eine Kollision beim Anlegen
# fängt der Unique-Index ab, deshalb die Wiederholungsschleife.
PUBLIC_ID_ATTEMPTS = 8

TOKEN_BYTES = 32
# Sucheinstieg für die Bearer-Auth. Muss zu dem Wert passen, den Migration
# 0005 für den übernommenen API_TOKEN geschrieben hat — wer ihn hier ändert,
# sperrt alle bestehenden Token aus.
TOKEN_PREFIX_LEN = 8


# --------------------------------------------------------------------------- #
# Passwörter
# --------------------------------------------------------------------------- #


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(SALT_BYTES)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=SCRYPT_DKLEN,
    )
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """Prüft ein Passwort gegen den gespeicherten Hash.

    Ein unbrauchbarer Hash (``!``, gesetzt von der Migration) passt auf keine
    Eingabe — der Benutzer existiert, kann sich aber nicht anmelden, bis
    jemand ``python -m app.users passwd`` läuft.
    """
    if not stored or stored == UNUSABLE_PASSWORD:
        return False

    try:
        scheme, n, r, p, salt_hex, digest_hex = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = bytes.fromhex(digest_hex)
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(salt_hex),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(expected),
        )
    except (ValueError, TypeError):
        # Ein kaputter Hash ist ein Konfigurationsfehler, aber hier ein
        # fehlgeschlagener Login — nicht ein 500 mitten im Anmeldeformular.
        log.warning("Unlesbarer Passwort-Hash")
        return False

    return secrets.compare_digest(expected, actual)


# --------------------------------------------------------------------------- #
# Bezeichner
# --------------------------------------------------------------------------- #


def normalize_handle(handle: str) -> str:
    """Anmeldename klein und ohne Randleerzeichen.

    NFKC zuerst, aus demselben Grund wie in ``aliases.normalize()``: sonst
    sind zwei optisch gleiche Namen zwei Konten.
    """
    return unicodedata.normalize("NFKC", handle).strip().lower()


def new_public_id() -> str:
    return "".join(secrets.choice(PUBLIC_ID_ALPHABET) for _ in range(PUBLIC_ID_LEN))


def normalize_public_id(value: str) -> str:
    """Eingetippte Benutzer-ID aufräumen: groß, ohne Leer- und Bindestriche.

    Bewusst **keine** Faltung von Verwechslungen (O→0, l→1): das Alphabet
    enthält von jedem dieser Paare gar kein Zeichen, es gäbe also kein Ziel,
    auf das gefaltet werden könnte. Wer ein O eintippt, hat sich vertan, und
    ein „Benutzer nicht gefunden" ist dann die ehrliche Antwort.
    """
    cleaned = unicodedata.normalize("NFKC", value).strip().upper()
    return cleaned.replace(" ", "").replace("-", "")


def new_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def token_prefix(token: str) -> str:
    return token[:TOKEN_PREFIX_LEN]


# --------------------------------------------------------------------------- #
# Lesen
# --------------------------------------------------------------------------- #


async def by_id(session: AsyncSession, user_id: uuid.UUID) -> User | None:
    return await session.get(User, user_id)


async def by_handle(session: AsyncSession, handle: str) -> User | None:
    return await session.scalar(select(User).where(User.handle == normalize_handle(handle)))


async def by_public_id(session: AsyncSession, public_id: str) -> User | None:
    return await session.scalar(
        select(User).where(User.public_id == normalize_public_id(public_id))
    )


async def by_api_token(session: AsyncSession, token: str) -> User | None:
    """Benutzer zu einem Bearer-Token, oder ``None``.

    Gesucht wird über den **Präfix**, verglichen wird der ganze Token mit
    ``compare_digest``. Ein ``WHERE api_token = :token`` wäre bequemer, würde
    das Geheimnis aber durch einen B-Tree-Vergleich schicken, dessen Laufzeit
    von der Zahl übereinstimmender Anfangszeichen abhängt. Der Präfix ist
    öffentlich genug, um indiziert gesucht zu werden.
    """
    if not token:
        return None

    user = await session.scalar(
        select(User).where(User.api_token_prefix == token_prefix(token))
    )
    if user is None:
        return None
    if not secrets.compare_digest(user.api_token, token):
        return None
    return user


async def count(session: AsyncSession) -> int:
    from sqlalchemy import func

    return int(await session.scalar(select(func.count()).select_from(User)) or 0)


async def all_users(session: AsyncSession) -> list[User]:
    """Nur für die CLI. Die Oberfläche zeigt **nie** eine Benutzerliste —
    wer teilen will, braucht die ID vom Gegenüber selbst."""
    result = await session.scalars(select(User).order_by(User.handle))
    return list(result)


# --------------------------------------------------------------------------- #
# Schreiben
# --------------------------------------------------------------------------- #


async def create_user(
    session: AsyncSession,
    handle: str,
    password: str | None = None,
    display_name: str | None = None,
    api_token: str | None = None,
    language: str | None = None,
) -> User:
    """Legt einen Benutzer an und gibt ihn zurück.

    Ohne ``password`` bekommt er den unbenutzbaren Hash und kann sich erst
    nach ``set_password`` anmelden. Sein API-Token gilt trotzdem — das ist der
    Zustand, in dem die Migration den übernommenen Altbestand hinterlässt.

    ``language`` ist die Oberflächensprache des neuen Kontos; ohne Angabe
    Deutsch. Anders als ``set_language`` wird hier **nicht** hart geprüft,
    sondern normalisiert: das Konto entsteht auf der Kommandozeile, und ein
    vertipptes ``--sprache`` soll kein halb angelegtes Konto hinterlassen.
    """
    normalized = normalize_handle(handle)
    if not normalized:
        raise ValueError("Anmeldename darf nicht leer sein")

    token = api_token or new_token()

    for attempt in range(PUBLIC_ID_ATTEMPTS):
        user = User(
            handle=normalized,
            display_name=display_name or normalized,
            public_id=new_public_id(),
            password_hash=hash_password(password) if password else UNUSABLE_PASSWORD,
            api_token=token,
            api_token_prefix=token_prefix(token),
            language=i18n.normalize(language),
        )
        session.add(user)
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            existing = await by_handle(session, normalized)
            if existing is not None:
                raise ValueError(f"Benutzer {normalized!r} gibt es schon") from None
            # Sonst war es eine Kollision auf public_id oder dem Token-Präfix.
            # Beides ist Zufall und beim nächsten Versuch weg.
            if attempt == PUBLIC_ID_ATTEMPTS - 1:
                raise
            token = api_token or new_token()
            continue

        await session.refresh(user)
        log.info("Benutzer %s angelegt (%s)", user.handle, user.public_id)
        return user

    raise RuntimeError("unerreichbar")  # pragma: no cover


async def set_password(session: AsyncSession, user: User, password: str) -> None:
    if not password:
        raise ValueError("Passwort darf nicht leer sein")
    user.password_hash = hash_password(password)
    await session.commit()


async def set_language(session: AsyncSession, user: User, language: str) -> str:
    """Stellt die Oberflächensprache dieses Kontos um.

    Prüft **hart** gegen ``i18n.LANGUAGES``, statt wie beim Lesen still auf
    Deutsch zurückzufallen: hier hat jemand ausdrücklich etwas gewählt, und
    eine Auswahl, die stumm etwas anderes speichert, als sie anzeigt, ist
    schlimmer als eine Fehlermeldung.
    """
    if language not in i18n.LANGUAGES:
        raise ValueError(i18n.t("error.unknown_language", user.language, language=language))

    user.language = language
    await session.commit()
    await session.refresh(user)
    log.info("Sprache für %s auf %s gestellt", user.handle, language)
    return user.language


async def set_timezone(session: AsyncSession, user: User, name: str) -> str:
    """Stellt die Zeitzone dieses Kontos um.

    Prüft **hart** gegen die Zonendatenbank, aus demselben Grund wie
    ``set_language``. Geprüft wird gegen ``zoneinfo`` und nicht gegen die
    kurze Auswahlliste im Formular: die ist eine Bequemlichkeit, keine Grenze.

    Die Umstellung verschiebt **Monatsgrenzen** und damit die Zahlen jeder
    Auswertung — deshalb steht sie hier im Log. Gespeicherte Zeitstempel rührt
    sie nicht an; sie sind und bleiben UTC.
    """
    if not timezones.is_valid(name):
        raise ValueError(i18n.t("error.unknown_timezone", user.language, timezone=name))

    user.timezone = name
    await session.commit()
    await session.refresh(user)
    log.info("Zeitzone für %s auf %s gestellt", user.handle, name)
    return user.timezone


async def set_theme(session: AsyncSession, user: User, name: str) -> str:
    """Stellt das Farbthema dieses Kontos um.

    Hart geprüft wie Sprache und Zeitzone — eine Auswahl, die stumm etwas
    anderes speichert, als sie anzeigt, ist schlimmer als eine Fehlermeldung.
    Hell oder dunkel entscheidet weiter das Betriebssystem; hier geht es nur um
    den Farbton.
    """
    if name not in themes.THEMES:
        raise ValueError(i18n.t("error.unknown_theme", user.language, theme=name))

    user.theme = name
    await session.commit()
    await session.refresh(user)
    return user.theme


async def rotate_token(session: AsyncSession, user: User) -> str:
    """Erzeugt einen neuen API-Token. Der alte gilt ab sofort nicht mehr."""
    token = new_token()
    user.api_token = token
    user.api_token_prefix = token_prefix(token)
    user.api_token_created_at = utcnow()
    await session.commit()
    await session.refresh(user)
    log.info("API-Token für %s erneuert", user.handle)
    return token


async def authenticate(session: AsyncSession, handle: str, password: str) -> User | None:
    """Anmeldung. ``None`` heißt: Name oder Passwort falsch — welches von
    beiden, wird bewusst nicht unterschieden."""
    user = await by_handle(session, handle)
    if user is None:
        # Trotzdem einmal hashen, damit ein nicht existierender Name nicht
        # messbar schneller antwortet als ein falsches Passwort.
        hash_password(password)
        return None

    if not verify_password(password, user.password_hash):
        return None
    return user
