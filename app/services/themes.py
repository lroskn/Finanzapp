"""Das Farbthema eines Kontos.

Vier Farbwelten, **je hell und dunkel**. Welche der beiden Fassungen greift,
entscheidet weiter das Betriebssystem (``prefers-color-scheme``) — das Thema
wählt den Farbton, nicht die Helligkeit. Zwei getrennte Einstellungen wären
zwei Fragen für eine Entscheidung, und eine App, die die Systemeinstellung
ignoriert, steht nachts als Leuchtkasten da.

Die Paletten selbst stehen in ``base.html`` und nicht hier: sie sind CSS, und
CSS gehört ins Stylesheet. Dieses Modul kennt nur die **Schlüssel** — was
gültig ist, in welcher Reihenfolge die Auswahl steht und worauf ein kaputter
Wert zurückfällt.

**Die Rampen sind nicht erfunden, sondern gedreht.** Die Ringfarben von
Nachtblau sind gegen echte Flächen gemessen (siehe CLAUDE.md, „Warum der Ring
einfarbig verläuft"). Die drei neuen übernehmen deren **Helligkeitsfolge**
exakt und ändern nur den Farbton; Abhebung gegen die Fläche, Schrittabstand und
Monotonie sind damit strukturell dieselben. Wer eine fünfte Welt ergänzt, macht
es genauso — eine frei gewählte Rampe fällt bei der Prüfung durch, und zwar in
genau einem der beiden Modi, was man beim Hinsehen nicht merkt.

Tolerant beim Lesen, eng beim Schreiben: dieselbe Aufteilung wie bei
``i18n.normalize()`` und ``timezones.normalize()``.
"""

from __future__ import annotations

# Reihenfolge ist die Reihenfolge in der Auswahl. Nachtblau steht vorn, weil es
# das Aussehen ist, das diese App bis August 2026 als einziges hatte.
THEMES: tuple[str, ...] = ("nachtblau", "graphit", "moos", "pflaume")

DEFAULT_THEME = THEMES[0]


def normalize(name: str | None) -> str:
    """Der gespeicherte Wert, oder die Vorgabe, wenn er unbrauchbar ist.

    Still: ein unbekanntes Thema soll die Seite in der Standardfarbe anzeigen
    und nicht mit einem Fehler abbrechen. Anders als bei der Zeitzone kostet
    ein Fehlgriff hier ohnehin nichts — es ist Farbe, keine Zahl.
    """
    if name in THEMES:
        return name  # type: ignore[return-value]
    return DEFAULT_THEME
