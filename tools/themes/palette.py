"""Kontrast- und Rampenprüfer für die vier Themes.

**Die Referenz ist Nachtblau**, die bestehende Palette aus base.html. Sie ist
gegen echte Flächen gemessen und dokumentiert; absolute Wunschschwellen von
außen anzulegen hieße, sie selbst durchfallen zu lassen (erster Versuch: die
hellen Rampenstufen liegen bewusst unter 3:1 gegen --bg, weil die Bedeutung an
der Legende hängt und nicht an der Erkennbarkeit der einzelnen Fläche).

Geprüft wird deshalb zweistufig:

* **absolut**, wo es um lesbaren Text geht — dort gilt WCAG, und Nachtblau
  hält es;
* **relativ zu Nachtblau** bei allem, was die Rampe betrifft: eine neue Palette
  darf nicht schlechter sein als die, die schon dasteht.
"""

from __future__ import annotations

import sys

# Text: absolute Schwellen. Nachtblau erfüllt sie, sie sind also nicht aus der
# Luft gegriffen, sondern die Latte, die schon liegt.
TEXT_RULES = [
    ("fg", "bg", 7.0),
    ("fg", "page", 7.0),
    ("muted", "bg", 4.5),
    ("muted", "page", 4.5),
    ("neg", "bg", 4.5),
    ("pos", "bg", 4.5),
    ("head-fg", "head-top", 4.5),
    ("head-fg", "head-bottom", 4.5),
    ("curve", "head-bottom", 3.0),
]

REFERENZ = "nachtblau"
# Etwas Luft, damit eine Palette nicht an der dritten Nachkommastelle scheitert.
TOLERANZ = 0.97


def srgb(hex_: str) -> tuple[float, float, float]:
    h = hex_.lstrip("#")
    return tuple(int(h[i : i + 2], 16) / 255 for i in (0, 2, 4))


def lin(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def luminance(hex_: str) -> float:
    r, g, b = (lin(c) for c in srgb(hex_))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    la, lb = luminance(a), luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def ramp_metrics(p: dict[str, str]) -> dict[str, float]:
    """Die Kennzahlen der Rampe: Abhebung, Schrittabstand, Abstand zu „Sonstiges"."""
    ramp = [p[f"ring-{i}"] for i in range(1, 6)]
    return {
        # Die schwächste Stufe gegen die Fläche — die helle Seite der Rampe.
        "min_bg": min(contrast(c, p["bg"]) for c in ramp),
        # Der engste Schritt. Darunter verschwimmen zwei Segmente.
        "min_step": min(contrast(a, b) for a, b in zip(ramp, ramp[1:])),
        # „Sonstiges" ist neutral und darf einer Stufe nahekommen — es steht
        # im Ring immer außen und trägt seinen eigenen Namen in der Legende.
        "min_rest": min(contrast(c, p["ring-rest"]) for c in ramp),
    }


def monoton(p: dict[str, str]) -> bool:
    lums = [luminance(p[f"ring-{i}"]) for i in range(1, 6)]
    return all(x < y for x, y in zip(lums, lums[1:])) or all(
        x > y for x, y in zip(lums, lums[1:])
    )


def check(palette: dict[str, str], referenz: dict[str, float]) -> list[str]:
    bad: list[str] = []

    for fg, bg, minimum in TEXT_RULES:
        got = contrast(palette[fg], palette[bg])
        if got < minimum:
            bad.append(f"{fg} auf {bg}: {got:.2f} < {minimum}")

    if not monoton(palette):
        bad.append("Rampe nicht monoton — dann ist sie keine Ordinalskala")

    got = ramp_metrics(palette)
    for key, label in [
        ("min_bg", "schwächste Stufe gegen bg"),
        ("min_step", "engster Schritt"),
        ("min_rest", "engster Abstand zu ring-rest"),
    ]:
        latte = referenz[key] * TOLERANZ
        if got[key] < latte:
            bad.append(f"{label}: {got[key]:.2f} < {latte:.2f} (Nachtblau: {referenz[key]:.2f})")

    return bad


def main() -> int:
    from paletten import THEMES

    fehler = 0
    for mode in ("light", "dark"):
        referenz = ramp_metrics(THEMES[REFERENZ][mode])
        print(f"\n=== {mode} — Latte aus {REFERENZ}: " + ", ".join(
            f"{k}={v:.2f}" for k, v in referenz.items()))
        for theme, modes in THEMES.items():
            bad = check(modes[mode], referenz)
            got = ramp_metrics(modes[mode])
            werte = " ".join(f"{k}={v:.2f}" for k, v in got.items())
            print(f"{'OK  ' if not bad else 'FAIL'} {theme:<10} {werte}")
            for line in bad:
                print(f"       {line}")
                fehler += 1
    return fehler


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
