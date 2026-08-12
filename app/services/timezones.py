"""Die Zeitzone eines Kontos.

**Gespeichert wird weiterhin ausschließlich UTC.** Diese Zone entscheidet nur,
wie ein Zeitstempel *gelesen* wird — und das an zwei Stellen, die
zusammengehören und deshalb nie auseinanderlaufen dürfen:

* was in der Oberfläche steht (``i18n.format_datetime`` über die Jinja-Filter),
* **in welchen Monat eine Buchung fällt** (``reporting.Period.tz``, die
  Monatsbalken, die Abo-Fälligkeiten).

Nur das erste zu drehen wäre die teuerste Halbheit, die hier möglich ist: eine
Buchung stünde sichtbar am 2. März und zählte im Februar mit. Genau davor
warnt CLAUDE.md unter „Monatsgrenzen sind menschlich" — bis August 2026 war
die Zone dafür die Konstante ``REPORT_TZ``, jetzt ist sie deren Vorgabewert.

**Tolerant beim Lesen, eng beim Schreiben.** ``normalize()`` fällt bei einem
kaputten Wert still auf :data:`DEFAULT_TIMEZONE` zurück — eine alte Zeile darf
keine Seite abräumen. ``is_valid()` prüft beim Schreiben hart gegen die
Zonendatenbank: eine Auswahl, die stumm etwas anderes speichert, als sie
anzeigt, ist schlimmer als eine Fehlermeldung. Dieselbe Aufteilung wie bei
``i18n.normalize()``.

**Die Auswahlliste ist kürzer als die Zonendatenbank.** ``zoneinfo`` kennt gut
vierhundert Zonen; das ist eine Auswahlliste, in der niemand etwas findet.
:data:`COMMON_TIMEZONES` ist eine Handauswahl, und wer wirklich
``Pacific/Chatham`` braucht, setzt es über ``POST /api/me/timezone`` — geprüft
wird dort gegen die volle Datenbank, nicht gegen diese Liste. Das Formular
hängt einen so gesetzten Wert als eigene Option vorn an, wie bei den Zahlarten.
"""

from __future__ import annotations

from zoneinfo import ZoneInfo, available_timezones

# Bleibt bei Europe/Berlin: das war die fest verdrahtete Zone dieser App, und
# ein Konto, das nie etwas eingestellt hat, soll sich weiter genauso verhalten.
DEFAULT_TIMEZONE = "Europe/Berlin"

# Handauswahl fürs Formular. Sortiert nach Region und darin nach Ost→West,
# nicht alphabetisch — eine Zeitzonenliste liest man an der Landkarte entlang.
COMMON_TIMEZONES: tuple[str, ...] = (
    "UTC",
    # Europa
    "Europe/Lisbon",
    "Europe/London",
    "Europe/Dublin",
    "Europe/Madrid",
    "Europe/Paris",
    "Europe/Brussels",
    "Europe/Amsterdam",
    "Europe/Berlin",
    "Europe/Zurich",
    "Europe/Vienna",
    "Europe/Rome",
    "Europe/Prague",
    "Europe/Warsaw",
    "Europe/Stockholm",
    "Europe/Helsinki",
    "Europe/Athens",
    "Europe/Bucharest",
    "Europe/Istanbul",
    "Europe/Moscow",
    # Amerika
    "America/Sao_Paulo",
    "America/Argentina/Buenos_Aires",
    "America/Santiago",
    "America/New_York",
    "America/Toronto",
    "America/Mexico_City",
    "America/Bogota",
    "America/Chicago",
    "America/Denver",
    "America/Los_Angeles",
    "America/Vancouver",
    "America/Anchorage",
    # Afrika und Naher Osten
    "Africa/Casablanca",
    "Africa/Lagos",
    "Africa/Cairo",
    "Africa/Johannesburg",
    "Africa/Nairobi",
    "Asia/Jerusalem",
    "Asia/Dubai",
    # Asien und Pazifik
    "Asia/Karachi",
    "Asia/Kolkata",
    "Asia/Bangkok",
    "Asia/Singapore",
    "Asia/Hong_Kong",
    "Asia/Shanghai",
    "Asia/Seoul",
    "Asia/Tokyo",
    "Australia/Perth",
    "Australia/Brisbane",
    "Australia/Sydney",
    "Pacific/Auckland",
)


def is_valid(name: str) -> bool:
    """Kennt die Zonendatenbank diese Zone?

    Bewusst gegen ``available_timezones()`` und nicht gegen
    :data:`COMMON_TIMEZONES`: die Auswahlliste ist eine Bequemlichkeit, keine
    Grenze. Wer über die API eine exotische Zone setzt, hat einen Grund dafür.
    """
    return name in available_timezones()


def normalize(name: str | None) -> str:
    """Der gespeicherte Wert, oder die Vorgabe, wenn er unbrauchbar ist.

    Still, nicht laut: ein kaputter Wert in einer alten Zeile soll die
    Buchungsliste anzeigen und nicht mit einem ``ZoneInfoNotFoundError``
    abbrechen. Falsch angezeigte Ortszeit ist ärgerlich, eine leere Seite ist
    schlimmer.
    """
    if name and is_valid(name):
        return name
    return DEFAULT_TIMEZONE


def zone(name: str | None) -> ZoneInfo:
    """Die ``ZoneInfo`` zu einem gespeicherten Wert, über :func:`normalize`."""
    return ZoneInfo(normalize(name))
