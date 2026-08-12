"""Oberflächensprache: Deutsch, Englisch, Spanisch.

Drei Festlegungen, die den Rest erklären:

**Ein Katalog pro Sprache, flache Schlüssel.** Kein gettext, keine ``.po``, kein
Kompilierschritt — die Kataloge sind Python-Dicts in ``de.py``/``en.py``/``es.py``
und werden mit dem Code deployt. Der Grund ist derselbe wie beim fehlenden
JS-Framework: auf diesem Host soll nichts gebaut werden müssen, damit die Seite
läuft. Der Preis wäre ein Katalog, der stillschweigend auseinanderläuft — dagegen
steht ``tests/test_i18n.py``, das für alle Sprachen dieselbe Schlüsselmenge
erzwingt.

**Übersetzt wird die Oberfläche, nicht die Daten.** Kategorien
(``Lebensmittel``) und Warengruppen (``Käse``) stehen als Freitext in der
Datenbank und im Wörterbuch, das sich alle Benutzer teilen. Sie hier zu
übersetzen hieße, dass derselbe Einkauf je nach eingestellter Sprache in zwei
verschiedene Ringsegmente fällt und das Wörterbuch zwei Einträge für denselben
Artikel bekommt. Was ein Mensch eingetippt hat, bleibt deshalb stehen, wie er es
eingetippt hat — siehe ``app/services/categories.py``.

**Sprache hängt am Benutzer, nicht am Browser.** ``users.language`` ist die
Quelle; ``negotiate()`` bewertet ``Accept-Language`` nur dort, wo es noch keinen
angemeldeten Benutzer gibt (die Anmeldeseite) und beim Anlegen eines Kontos.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from app.i18n import de as _de
from app.i18n import en as _en
from app.i18n import es as _es

DEFAULT_LANGUAGE = "de"

# Reihenfolge ist zugleich die Reihenfolge im Umschalter.
LANGUAGES: tuple[str, ...] = ("de", "en", "es")

# Endonyme: eine Sprache steht in der Auswahl so da, wie sie sich selbst nennt.
# Wer auf eine englische Oberfläche gestellt ist und zurück will, sucht
# „Deutsch" und nicht „German".
LANGUAGE_LABELS: dict[str, str] = {
    "de": "Deutsch",
    "en": "English",
    "es": "Español",
}

# Das ``lang``-Attribut des ``<html>``-Elements. Kein reines Kürzel, damit
# Browser und Vorleseprogramme eine konkrete Region bekommen.
HTML_LANG: dict[str, str] = {
    "de": "de-DE",
    "en": "en-US",
    "es": "es-ES",
}

CATALOGS: dict[str, dict[str, str]] = {
    "de": _de.MESSAGES,
    "en": _en.MESSAGES,
    "es": _es.MESSAGES,
}


@dataclass(frozen=True, slots=True)
class NumberFormat:
    """Wie Zahlen, Geld und Datum in einer Sprache geschrieben werden.

    Bewusst eine eigene Tabelle statt ``locale.setlocale`` oder ``babel``:
    ``setlocale`` ist prozessweit und in einem async-Server damit ein
    Fernwirkungs-Schalter, und ``babel`` wäre ein 30-MB-Paket auf einer Platte,
    die der Engpass dieser Maschine ist (siehe CLAUDE.md).

    Datum wird **nicht** über ``strftime`` mit ``%b`` gebaut: das zieht die
    Monatsnamen aus der LC_TIME des Prozesses, und die steht im Container auf
    ``C``. Ein spanischer Monatsname käme dort nie heraus. Die Namen stehen
    deshalb im Katalog und werden hier eingesetzt.
    """

    group: str
    decimal: str
    # Uhrzeit bleibt in allen drei Sprachen 24-stündig. Die Zeiten in dieser App
    # stehen ausnahmslos in Tabellen und tragen die Zone in der Fußzeile; ein
    # „2:30 PM" daneben wäre schmaler lesbar, nicht besser.
    date: str  # {d}, {m}, {mon}, {y}
    date_time: str  # {date}, {time}
    percent: str  # {value}
    money: str  # {amount}, {currency}


NUMBER_FORMATS: dict[str, NumberFormat] = {
    "de": NumberFormat(
        group=".",
        decimal=",",
        date="{d:02d}.{m:02d}.{y}",
        date_time="{date} {time}",
        percent="{value} %",
        money="{amount} {currency}",
    ),
    "en": NumberFormat(
        group=",",
        decimal=".",
        # Kein "08/09/2026": das liest sich je nach Herkunft als 8. September
        # oder als 9. August, und in einer Buchungsliste ist das genau die
        # Verwechslung, die niemand bemerkt. Der Monatsname schließt sie aus.
        date="{mon} {d}, {y}",
        date_time="{date} {time}",
        percent="{value}%",
        money="{amount} {currency}",
    ),
    "es": NumberFormat(
        group=".",
        decimal=",",
        date="{d} {mon} {y}",
        date_time="{date} {time}",
        percent="{value} %",
        money="{amount} {currency}",
    ),
}


def normalize(value: str | None) -> str:
    """Ein beliebiges Sprachkürzel auf eine unterstützte Sprache abbilden.

    ``en-GB`` wird ``en``, alles Unbekannte wird Deutsch. Bewusst tolerant: der
    Wert kommt aus einem Header, aus einer Formularauswahl oder aus einer alten
    DB-Zeile, und keiner dieser Wege verdient einen Fehler.
    """
    if not value:
        return DEFAULT_LANGUAGE
    code = value.strip().lower().replace("_", "-").split("-", 1)[0]
    return code if code in CATALOGS else DEFAULT_LANGUAGE


def negotiate(accept_language: str | None) -> str:
    """Die beste unterstützte Sprache aus einem ``Accept-Language``-Header.

    Nur für Seiten ohne angemeldeten Benutzer. Sobald jemand ein Konto hat,
    entscheidet ``users.language`` — sonst spränge die Oberfläche um, wenn
    dieselbe Person den Browser wechselt.
    """
    if not accept_language:
        return DEFAULT_LANGUAGE

    ranked: list[tuple[float, int, str]] = []
    for index, part in enumerate(accept_language.split(",")):
        token, _, params = part.strip().partition(";")
        if not token:
            continue
        quality = 1.0
        for param in params.split(";"):
            key, _, raw = param.partition("=")
            if key.strip() == "q":
                try:
                    quality = float(raw)
                except ValueError:
                    quality = 0.0
        if token.strip() == "*":
            continue
        code = normalize(token)
        # normalize() fällt auf Deutsch zurück; ein "fr" darf hier aber nicht
        # als Deutschwunsch durchgehen, sonst gewinnt die erstbeste fremde
        # Sprache gegen ein späteres, echtes "de".
        if code == DEFAULT_LANGUAGE and not token.strip().lower().startswith("de"):
            continue
        # Der Index hält die Reihenfolge bei gleichem q stabil.
        ranked.append((-quality, index, code))

    if not ranked:
        return DEFAULT_LANGUAGE
    ranked.sort()
    return ranked[0][2]


def t(key: str, lang: str = DEFAULT_LANGUAGE, /, **params: object) -> str:
    """Ein Text aus dem Katalog, mit ``{platzhalter}`` gefüllt.

    Fällt in dieser Reihenfolge zurück: gewünschte Sprache → Deutsch → der
    Schlüssel selbst. Der letzte Schritt ist Absicht: eine fehlende Übersetzung
    soll als ``nav.report`` in der Oberfläche stehen und nicht die Seite mit
    einem ``KeyError`` abräumen. Gefunden wird sie trotzdem, weil
    ``tests/test_i18n.py`` auf gleiche Schlüsselmengen besteht.

    Bei ``count`` wird gebeugt: liegt ``<key>.one`` im Katalog, entscheidet
    ``count == 1`` zwischen ``.one`` und ``.other``. Alle drei Sprachen
    unterscheiden genau diese zwei Formen.
    """
    catalog = CATALOGS.get(normalize(lang), CATALOGS[DEFAULT_LANGUAGE])
    fallback = CATALOGS[DEFAULT_LANGUAGE]

    lookup = key
    if "count" in params and (f"{key}.one" in catalog or f"{key}.one" in fallback):
        lookup = f"{key}.one" if params["count"] == 1 else f"{key}.other"

    template = catalog.get(lookup, fallback.get(lookup))
    if template is None:
        return key
    if not params:
        return template
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):  # pragma: no cover - defensiv
        # Ein kaputter Platzhalter darf die Seite nicht abräumen; der Rohtext
        # ist immer noch lesbarer als eine Fehlerseite.
        return template


def number_format(lang: str) -> NumberFormat:
    return NUMBER_FORMATS[normalize(lang)]


def html_lang(lang: str) -> str:
    return HTML_LANG[normalize(lang)]


def month_name(month: int, lang: str, *, abbr: bool = False) -> str:
    """Der Name eines Monats (1…12) in der gewünschten Sprache."""
    key = f"month.abbr.{month}" if abbr else f"month.{month}"
    return t(key, lang)


def format_date(value: datetime | date, lang: str) -> str:
    """Ein Datum in der Schreibweise der Sprache.

    Ohne ``strftime``: dessen ``%b``/``%B`` ziehen die Monatsnamen aus der
    LC_TIME des Prozesses, und die steht im Container auf ``C``. Ein spanischer
    Monatsname käme dort nie heraus, und ``setlocale`` wäre in einem
    async-Server ein prozessweiter Schalter mit Fernwirkung.
    """
    fmt = number_format(lang)
    return fmt.date.format(
        d=value.day,
        m=value.month,
        mon=month_name(value.month, lang, abbr=True),
        y=value.year,
    )


def format_time(value: datetime, lang: str) -> str:
    """Uhrzeit, in allen Sprachen 24-stündig.

    Die Zeiten dieser App stehen ausnahmslos in Tabellen, und die Zone steht in
    der Fußzeile; ein „2:30 PM" wäre dort schmaler lesbar, nicht freundlicher.

    Gedreht wird **vorher**, in ``app/web/views.py:_local``. Diese Funktion
    formatiert nur, was sie bekommt — sie kennt keine Zone und soll auch keine
    kennen, sonst gäbe es zwei Stellen, an denen umgerechnet wird.
    """
    del lang  # bewusst gleich in allen Sprachen — siehe Docstring
    return f"{value.hour:02d}:{value.minute:02d}"


def format_datetime(value: datetime, lang: str) -> str:
    return number_format(lang).date_time.format(
        date=format_date(value, lang), time=format_time(value, lang)
    )


def catalog_for(lang: str, prefix: str) -> dict[str, str]:
    """Der Teil eines Katalogs unter einem Präfix, ohne das Präfix.

    Damit reicht base.html den JS-Teil (``js.*``) in einem Rutsch ins Markup
    weiter, statt jeden Satz einzeln in eine Variable zu schreiben.
    """
    code = normalize(lang)
    merged = {**CATALOGS[DEFAULT_LANGUAGE], **CATALOGS[code]}
    cut = len(prefix)
    return {k[cut:]: v for k, v in sorted(merged.items()) if k.startswith(prefix)}


__all__ = [
    "CATALOGS",
    "DEFAULT_LANGUAGE",
    "HTML_LANG",
    "LANGUAGES",
    "LANGUAGE_LABELS",
    "NUMBER_FORMATS",
    "NumberFormat",
    "catalog_for",
    "format_date",
    "format_datetime",
    "format_time",
    "html_lang",
    "month_name",
    "negotiate",
    "normalize",
    "number_format",
    "t",
]
