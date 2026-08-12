"""Die vier Farbwelten.

Farbe kann kein Test beurteilen. Was er kann, ist die **Vollständigkeit** und
die **Konsistenz** prüfen — und genau dort sitzen die Fehler, die man beim
Hinsehen nicht bemerkt: eine Palette, die in einem der beiden Modi nur halb
definiert ist, oder ein Vorschautupfer, der eine Farbe zeigt, die es im Thema
gar nicht gibt.

Die Rampen selbst sind nicht erfunden, sondern aus der gemessenen Rampe von
Nachtblau abgeleitet (gleiche Helligkeitsfolge, anderer Farbton). Deshalb
prüft ``TestRampen`` genau das nach: Monotonie und Abstände dürfen von der
Referenz nicht abweichen.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from httpx import AsyncClient

from app import i18n
from app.schemas.auth import ThemeChange
from app.services import themes
from tests.conftest import AUTH

BASE_HTML = (Path(__file__).resolve().parent.parent / "app" / "templates" / "base.html").read_text(
    encoding="utf-8"
)

# Die Variablen, die eine Palette vollständig machen. --neg/--pos fehlen
# absichtlich: sie sind Signalfarben und in allen Themes dieselben.
FARBEN = ("page", "bg", "fg", "muted", "line", "head-top", "head-bottom")
RAMPE = tuple(f"ring-{i}" for i in range(1, 6))


def _block(theme: str, dark: bool) -> str:
    """Der CSS-Block eines Themes in einem Modus."""
    if theme == themes.DEFAULT_THEME:
        # Nachtblau steht auf blankem :root, ohne data-theme.
        muster = r"@media \(prefers-color-scheme: dark\) \{\s*:root \{(.*?)\n      \}" if dark \
            else r":root \{\s*color-scheme.*?\n    \}"
    else:
        muster = (
            rf'@media \(prefers-color-scheme: dark\) \{{\s*:root\[data-theme="{theme}"\] \{{(.*?)\}}'
            if dark
            else rf':root\[data-theme="{theme}"\] \{{(.*?)\}}'
        )
    treffer = re.search(muster, BASE_HTML, re.S)
    assert treffer, f"kein CSS-Block für {theme}/{'dark' if dark else 'light'}"
    return treffer.group(0)


def _werte(block: str) -> dict[str, str]:
    return dict(re.findall(r"--([\w-]+):\s*(#[0-9a-f]{6})", block))


def srgb_luminanz(hex_: str) -> float:
    h = hex_.lstrip("#")
    kanal = []
    for i in (0, 2, 4):
        c = int(h[i : i + 2], 16) / 255
        kanal.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * kanal[0] + 0.7152 * kanal[1] + 0.0722 * kanal[2]


def kontrast(a: str, b: str) -> float:
    la, lb = srgb_luminanz(a), srgb_luminanz(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


class TestVokabular:
    def test_es_sind_vier(self) -> None:
        """Vier reichen — mehr Auswahl ist bei Farbe keine bessere Auswahl."""
        assert len(themes.THEMES) == 4
        assert len(set(themes.THEMES)) == 4

    def test_die_vorgabe_ist_das_bisherige_aussehen(self) -> None:
        """Ein Konto, das nie etwas einstellt, sieht aus wie vor Migration 0012."""
        assert themes.DEFAULT_THEME == "nachtblau"
        assert themes.THEMES[0] == themes.DEFAULT_THEME

    def test_lesen_ist_nachsichtig(self) -> None:
        assert themes.normalize("regenbogen") == themes.DEFAULT_THEME
        assert themes.normalize(None) == themes.DEFAULT_THEME
        assert themes.normalize("moos") == "moos"

    def test_das_schema_kennt_dieselben_vier(self) -> None:
        """Sonst ist ein Thema wählbar und die API weist es mit 422 ab."""
        erlaubt = ThemeChange.model_fields["theme"].annotation.__args__
        assert set(erlaubt) == set(themes.THEMES)

    def test_jedes_thema_hat_in_jeder_sprache_einen_namen(self) -> None:
        """Der Fehler, den man auf einer deutschen Oberfläche nie sieht.

        Der Name läuft über den ``thema``-Filter und nicht über ein literales
        ``t()`` im Template — der Schlüssel-Scanner in test_i18n.py sieht ihn
        deshalb nicht, und die Prüfung muss hier stehen.
        """
        for lang in i18n.LANGUAGES:
            for name in themes.THEMES:
                assert f"theme.{name}" in i18n.CATALOGS[lang], (lang, name)


class TestPaletten:
    @pytest.mark.parametrize("theme", themes.THEMES)
    @pytest.mark.parametrize("dark", [False, True])
    def test_jede_palette_ist_vollstaendig(self, theme: str, dark: bool) -> None:
        """Eine halb definierte Palette erbt den Rest von Nachtblau.

        Das sieht nicht kaputt aus, sondern nur „etwas anders" — und genau
        deshalb fällt es niemandem auf.
        """
        werte = _werte(_block(theme, dark))
        fehlt = [name for name in (*FARBEN, *RAMPE) if name not in werte]
        assert not fehlt, f"{theme}/{'dark' if dark else 'light'}: {fehlt}"

    @pytest.mark.parametrize("theme", themes.THEMES)
    def test_hell_und_dunkel_unterscheiden_sich(self, theme: str) -> None:
        hell = _werte(_block(theme, dark=False))
        dunkel = _werte(_block(theme, dark=True))
        assert srgb_luminanz(hell["bg"]) > srgb_luminanz(dunkel["bg"])
        assert srgb_luminanz(hell["fg"]) < srgb_luminanz(dunkel["fg"])

    @pytest.mark.parametrize("theme", themes.THEMES)
    @pytest.mark.parametrize("dark", [False, True])
    def test_text_bleibt_lesbar(self, theme: str, dark: bool) -> None:
        werte = _werte(_block(theme, dark))
        assert kontrast(werte["fg"], werte["bg"]) >= 7.0
        assert kontrast(werte["fg"], werte["page"]) >= 7.0
        assert kontrast(werte["muted"], werte["bg"]) >= 4.5


class TestRampen:
    """Die Rampen sind gedreht, nicht erfunden — das prüft sich nachrechnen."""

    @pytest.mark.parametrize("theme", themes.THEMES)
    @pytest.mark.parametrize("dark", [False, True])
    def test_die_rampe_ist_monoton(self, theme: str, dark: bool) -> None:
        """Ohne Monotonie ist sie keine Ordinalskala mehr, sondern Dekoration."""
        werte = _werte(_block(theme, dark))
        lums = [srgb_luminanz(werte[name]) for name in RAMPE]
        steigend = all(a < b for a, b in zip(lums, lums[1:]))
        fallend = all(a > b for a, b in zip(lums, lums[1:]))
        assert steigend or fallend, lums

    @pytest.mark.parametrize("theme", themes.THEMES)
    @pytest.mark.parametrize("dark", [False, True])
    def test_die_kennzahlen_halten_die_referenz(self, theme: str, dark: bool) -> None:
        """Nachtblau ist gemessen; die anderen drei dürfen nicht schlechter sein.

        Geprüft wird, was für eine Rampe zählt: dass sich die schwächste Stufe
        noch von der Fläche abhebt und dass benachbarte Stufen auseinander
        liegen. Beides ergibt sich aus der übernommenen Helligkeitsfolge — der
        Test hält fest, dass jemand sie nicht doch von Hand „verbessert" hat.
        """
        referenz = _werte(_block(themes.DEFAULT_THEME, dark))
        werte = _werte(_block(theme, dark))

        def kennzahlen(p: dict[str, str]) -> tuple[float, float]:
            rampe = [p[name] for name in RAMPE]
            return (
                min(kontrast(c, p["bg"]) for c in rampe),
                min(kontrast(a, b) for a, b in zip(rampe, rampe[1:])),
            )

        soll_bg, soll_step = kennzahlen(referenz)
        ist_bg, ist_step = kennzahlen(werte)
        assert ist_bg >= soll_bg * 0.97, f"{ist_bg:.2f} < {soll_bg:.2f}"
        assert ist_step >= soll_step * 0.97, f"{ist_step:.2f} < {soll_step:.2f}"


class TestVorschau:
    @pytest.mark.parametrize("theme", themes.THEMES)
    def test_die_tupfer_stammen_aus_der_rampe(self, theme: str) -> None:
        """Die eine Wiederholung im Stylesheet, und deshalb dieser Test.

        Die Auswahl zeigt alle vier Themen gleichzeitig, während ``:root``
        immer nur eines trägt — ein ``var(--ring-2)`` zeigte viermal dieselbe
        Farbe. Die Tupfer stehen also als Literale da, und ohne diesen Test
        driften sie von der Rampe weg, sobald jemand eine Palette anfasst.
        """
        tupfer = re.findall(
            rf'\.theme-choice\[data-theme="{theme}"\]\s+i:nth-child\(\d\) \{{ background: (#[0-9a-f]{{6}}); \}}',
            BASE_HTML,
        )
        assert len(tupfer) == 3, f"{theme}: {tupfer}"

        rampe = set(_werte(_block(theme, dark=False))[name] for name in RAMPE)
        assert set(tupfer) <= rampe, f"{theme}: {set(tupfer) - rampe}"


class TestApi:
    async def test_umstellen_und_auslesen(self, client: AsyncClient) -> None:
        res = await client.post("/api/me/theme", headers=AUTH, json={"theme": "moos"})
        assert res.status_code == 200
        assert res.json()["theme"] == "moos"
        assert (await client.get("/api/me", headers=AUTH)).json()["theme"] == "moos"

    async def test_unbekanntes_thema_ist_422(self, client: AsyncClient) -> None:
        res = await client.post("/api/me/theme", headers=AUTH, json={"theme": "regenbogen"})
        assert res.status_code == 422


class TestSeite:
    async def test_die_vorgabe_setzt_kein_attribut(self, web_client: AsyncClient) -> None:
        """Nachtblau ist die Fassung auf blankem ``:root``.

        Damit greift sie auch, wenn der Wert fehlt oder unbekannt ist — ein
        ``data-theme="nachtblau"`` bräuchte einen eigenen CSS-Block, der
        dasselbe noch einmal sagt.
        """
        body = (await web_client.get("/buchungen")).text
        assert "data-theme=" not in body.split("<head>")[0]

    async def test_ein_gewaehltes_thema_steht_am_html(
        self, client: AsyncClient, web_client: AsyncClient
    ) -> None:
        await client.post("/api/me/theme", headers=AUTH, json={"theme": "pflaume"})
        body = (await web_client.get("/buchungen")).text
        assert '<html lang="de-DE" data-theme="pflaume">' in body

    async def test_die_einstellungen_zeigen_alle_vier(self, web_client: AsyncClient) -> None:
        body = (await web_client.get("/einstellungen")).text
        for name in themes.THEMES:
            assert f'data-theme="{name}"' in body
        # Auf ``type="radio"`` mitgezählt: ein blankes ``name="theme"`` träfe
        # auch den Selektor im Skript von base.html.
        assert body.count('type="radio" name="theme"') == len(themes.THEMES)
