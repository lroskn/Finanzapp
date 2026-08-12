"""Icons für Abos: holen, prüfen, ablegen.

Die Kachel mit dem Anfangsbuchstaben (``subscriptions.icon_letter``) ist der
Normalfall und funktioniert immer. Dieses Modul ist der Aufsatz darauf: wer
eine Domain angibt, bekommt einmalig das Favicon des Dienstes geholt und
lokal abgelegt; wem das Ergebnis nicht gefällt, lädt selbst eines hoch.

**Es wird genau einmal geholt, dann nie wieder.** Danach liegt die Datei unter
``DATA_DIR`` und die App braucht kein Netz mehr. Das ist der Grund, warum das
überhaupt vertretbar ist: die Anwendung bekommt keine laufende Abhängigkeit
von einem fremden Server, sondern macht einen einzelnen, vom Menschen
ausgelösten Abruf.

**Kein Favicon-Dienst eines Dritten.** Der bequeme Weg wäre
``google.com/s2/favicons?domain=…`` mit deutlich besserer Trefferquote — und
er meldete Google Stück für Stück, welche Abos hier laufen. Geholt wird
deshalb direkt beim Dienst selbst, und wenn das danebengeht, bleibt die
Buchstabenkachel.

Drei Vorsichtsmaßnahmen, die alle denselben Grund haben — die Domain kommt aus
einem Eingabefeld:

* **Nur öffentliche Ziele.** Ohne Prüfung ließe sich die App dazu bringen, auf
  ``ocr:8080`` oder ``db:5432`` im eigenen Compose-Netz zuzugreifen. Das ist
  hier kein Angriffsszenario — Konten legt die CLI an, und es sind zwei bis
  drei —, aber ein Vertipper soll die Anwendung nicht an interne Dienste
  klopfen lassen. Geprüft wird die **aufgelöste Adresse**, nicht der Name, und
  bei jeder Umleitung erneut.
* **Der Inhalt entscheidet, nicht der Header.** Ein Server, der eine
  HTML-Fehlerseite mit ``Content-Type: image/png`` ausliefert, ist keine
  Seltenheit. Erkannt wird deshalb an den Magic Bytes.
* **Kein SVG.** Es käme aus fremder Hand und läge danach unter unserer eigenen
  Herkunft; wer die Bild-URL direkt aufruft, bekäme es als Dokument gerendert,
  und ein ``<script>`` darin liefe. In einem ``<img>`` wäre es harmlos, aber
  die Datei ist ja auch direkt erreichbar.
"""

from __future__ import annotations

import ipaddress
import logging
import socket
from dataclasses import dataclass
from pathlib import Path

import httpx

from app.config import Settings
from app.models.subscription import Subscription

log = logging.getLogger(__name__)

# Favicons sind Kilobytes. Die Grenze schützt die Platte, die auf diesem Host
# der Engpass ist — und einen Server, der statt eines Icons einen Film liefert.
MAX_ICON_BYTES = 512 * 1024
FETCH_TIMEOUT_S = 5.0
MAX_REDIRECTS = 3

# Wonach an einer Domain gesucht wird, in dieser Reihenfolge. Das
# Apple-Touch-Icon zuerst, weil es typisch 180×180 ist; ``favicon.ico`` ist
# dafür fast überall vorhanden. Bewusst **kein** Parsen des HTML nach
# ``<link rel="icon">``: das wäre ein zweiter Abruf, ein HTML-Parser und ein
# weiterer Satz Regeln für relative URLs — für einen Treffer mehr bei jedem
# fünften Dienst.
CANDIDATE_PATHS = (
    "/apple-touch-icon.png",
    "/apple-touch-icon-precomposed.png",
    "/favicon.ico",
)

# Magic Bytes → (Endung, Content-Type). SVG fehlt mit Absicht, siehe Modulkopf.
_SIGNATURES: tuple[tuple[bytes, str, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", ".png", "image/png"),
    (b"\xff\xd8\xff", ".jpg", "image/jpeg"),
    (b"GIF87a", ".gif", "image/gif"),
    (b"GIF89a", ".gif", "image/gif"),
    (b"\x00\x00\x01\x00", ".ico", "image/x-icon"),
)

SOURCE_UPLOAD = "upload"


class IconError(Exception):
    """Das Icon ließ sich nicht holen. Trägt einen Katalogschlüssel."""

    def __init__(self, key: str, **params: object) -> None:
        self.key = key
        self.params = params
        super().__init__(key)


@dataclass(frozen=True)
class Icon:
    data: bytes
    extension: str
    content_type: str


# --------------------------------------------------------------------------
# Prüfen
# --------------------------------------------------------------------------


def sniff(data: bytes) -> Icon | None:
    """Erkennt das Format am Inhalt. ``None``, wenn es kein erlaubtes Bild ist."""
    for magic, extension, content_type in _SIGNATURES:
        if data.startswith(magic):
            return Icon(data=data, extension=extension, content_type=content_type)
    return None


def normalize_domain(raw: str) -> str:
    """``https://www.netflix.com/de/`` → ``www.netflix.com``.

    Nimmt entgegen, was Menschen in ein Feld tippen: mit Schema, mit Pfad, mit
    Leerzeichen. Was übrig bleibt, muss ein Hostname mit Punkt sein — ohne
    Punkt ist es ein Name aus dem internen Netz (``ocr``, ``db``) und kein
    Dienst im Internet.
    """
    value = raw.strip().lower()
    if "//" in value:
        value = value.split("//", 1)[1]
    value = value.split("/", 1)[0].split("?", 1)[0]
    # Ein Port im Feld ist entweder ein Vertipper oder ein interner Dienst.
    if ":" in value:
        raise IconError("error.icon_domain_invalid", domain=raw)
    if not value or "." not in value or value.startswith(".") or value.endswith("."):
        raise IconError("error.icon_domain_invalid", domain=raw)
    if any(c.isspace() for c in value):
        raise IconError("error.icon_domain_invalid", domain=raw)
    return value


def _resolves_to_public_address(host: str) -> bool:
    """Ob **jede** aufgelöste Adresse öffentlich ist.

    Der Name allein sagt nichts: ``interner.example.com`` darf problemlos auf
    ``127.0.0.1`` zeigen. Geprüft wird deshalb, was der Resolver liefert.

    Das bleibt ein Zeitfenster (aufgelöst wird hier, verbunden gleich darauf,
    und dazwischen könnte sich die Antwort ändern). Ein wasserdichter Schutz
    bräuchte einen eigenen Socket-Hook; das steht in keinem Verhältnis zu
    einem Haushalt mit drei Konten und einem Feld für ein Logo.
    """
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        return False

    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if (
            address.is_private
            or address.is_loopback
            or address.is_link_local
            or address.is_reserved
            or address.is_multicast
            or address.is_unspecified
        ):
            return False
    return bool(infos)


# --------------------------------------------------------------------------
# Holen
# --------------------------------------------------------------------------


async def _get(client: httpx.AsyncClient, url: str) -> httpx.Response | None:
    """Ein GET, Umleitungen von Hand verfolgt.

    ``follow_redirects=True`` wäre kürzer und hier falsch: eine erlaubte Domain
    dürfte dann auf ``127.0.0.1`` umleiten, und die Prüfung von oben liefe ins
    Leere. Jeder Sprung wird deshalb einzeln geprüft.
    """
    for _ in range(MAX_REDIRECTS + 1):
        try:
            response = await client.get(url)
        except httpx.HTTPError:
            return None

        if response.is_redirect:
            ziel = response.headers.get("location")
            if not ziel:
                return None
            url = str(response.next_request.url if response.next_request else ziel)
            host = httpx.URL(url).host
            if not host or not _resolves_to_public_address(host):
                log.info("Icon-Abruf: Umleitung auf nicht-öffentliches Ziel %s abgelehnt", url)
                return None
            continue

        return response

    return None


async def fetch(domain: str, *, transport: httpx.AsyncBaseTransport | None = None) -> Icon:
    """Holt das Favicon einer Domain. Wirft ``IconError``, wenn nichts taugt.

    ``transport`` ist für Tests da — ohne echtes Netz gäbe es hier sonst
    nichts zu prüfen.
    """
    host = normalize_domain(domain)
    # Beim eingespannten Transport wird nicht aufgelöst: der Test hat kein DNS,
    # und der Transport zeigt ohnehin nicht ins Netz.
    if transport is None and not _resolves_to_public_address(host):
        raise IconError("error.icon_domain_blocked", domain=host)

    async with httpx.AsyncClient(
        timeout=FETCH_TIMEOUT_S,
        transport=transport,
        follow_redirects=False,
        headers={"User-Agent": "finance-tracker/1.0 (+selfhosted)"},
    ) as client:
        for pfad in CANDIDATE_PATHS:
            response = await _get(client, f"https://{host}{pfad}")
            if response is None or response.status_code != 200:
                continue

            data = response.content
            if not data or len(data) > MAX_ICON_BYTES:
                continue

            icon = sniff(data)
            if icon is not None:
                log.info("Icon für %s geholt: %s, %d Bytes", host, pfad, len(data))
                return icon

    raise IconError("error.icon_not_found", domain=host)


# --------------------------------------------------------------------------
# Ablegen
# --------------------------------------------------------------------------


def storage_path(settings: Settings, sub: Subscription, extension: str) -> Path:
    """``<DATA_DIR>/subscriptions/<user_id>/<abo_id><ext>``

    Der Benutzer steht im Pfad, aus demselben Grund wie bei den Belegen: ohne
    ihn zeigten die Ablagen zweier Konten auf denselben Ort.
    """
    return settings.subscription_icons_dir / str(sub.user_id) / f"{sub.id}{extension}"


def store(settings: Settings, sub: Subscription, icon: Icon, source: str) -> Path:
    """Schreibt das Bild und gibt den Pfad zurück. Räumt eine ältere Fassung weg.

    Setzt die Felder am Objekt, **committet aber nicht** — das tut der
    Aufrufer zusammen mit allem anderen.
    """
    remove_file(settings, sub)

    ziel = storage_path(settings, sub, icon.extension)
    ziel.parent.mkdir(parents=True, exist_ok=True)
    ziel.write_bytes(icon.data)

    sub.icon_path = str(ziel)
    sub.icon_source = source
    return ziel


def remove_file(settings: Settings, sub: Subscription) -> None:
    """Löscht die Bilddatei, falls es eine gibt. Fasst die Spalten nicht an."""
    if not sub.icon_path:
        return
    try:
        Path(sub.icon_path).unlink(missing_ok=True)
    except OSError:  # pragma: no cover - Rechte, Mount weg
        log.warning("Icon %s ließ sich nicht löschen", sub.icon_path)


def clear(settings: Settings, sub: Subscription) -> None:
    """Datei weg, Spalten leer — zurück zur Buchstabenkachel."""
    remove_file(settings, sub)
    sub.icon_path = None
    sub.icon_source = None


def content_type_of(sub: Subscription) -> str:
    """Der Content-Type zur abgelegten Datei, abgeleitet aus ihrer Endung."""
    if sub.icon_path:
        suffix = Path(sub.icon_path).suffix.lower()
        for _, extension, content_type in _SIGNATURES:
            if extension == suffix:
                return content_type
    return "application/octet-stream"
