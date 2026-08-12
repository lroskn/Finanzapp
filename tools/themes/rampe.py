"""Rampen bauen statt raten.

Nachtblau ist gemessen. Statt drei neue Rampen zu erfinden und sie gegen die
Referenz zu prüfen, wird hier die **Helligkeitsfolge von Nachtblau übernommen**
und nur der Farbton gedreht. Damit sind Abhebung, Schrittabstand und Monotonie
strukturell identisch — geprüft wird trotzdem, aber es kann nicht mehr viel
schiefgehen.
"""
import colorsys
from palette import luminance, srgb

def hls(hex_):
    r, g, b = srgb(hex_)
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    return h, l, s

def hex_from(h, l, s):
    r, g, b = colorsys.hls_to_rgb(h, l, s)
    return "#" + "".join(f"{round(max(0, min(1, c)) * 255):02x}" for c in (r, g, b))

def at_luminance(h, s, ziel):
    """Die HLS-Helligkeit suchen, bei der die Farbe die Ziel-Luminanz trifft."""
    lo, hi = 0.0, 1.0
    for _ in range(40):
        mid = (lo + hi) / 2
        if luminance(hex_from(h, mid, s)) < ziel:
            lo = mid
        else:
            hi = mid
    return hex_from(h, (lo + hi) / 2, s)

def ramp(referenz, hue, sat_scale=1.0):
    """Die Rampe von ``referenz`` auf einen neuen Farbton drehen."""
    out = []
    for stufe in referenz:
        _, _, s = hls(stufe)
        out.append(at_luminance(hue, min(1.0, s * sat_scale), luminance(stufe)))
    return out

NB_LIGHT = ["#0d366b", "#1c5cab", "#2a78d6", "#5598e7", "#86b6ef"]
NB_DARK  = ["#cde2fb", "#86b6ef", "#3987e5", "#256abf", "#184f95"]

# Farbtöne: Bronze, Moosgrün, Pflaume. Nachtblau liegt bei ~0.60.
# Sättigung je Farbton gedämpft: Grün und Violett wirken bei gleicher
# Luminanz deutlich greller als Blau, ungedämpft sähe die Rampe neon aus.
HUES = {"graphit": (35 / 360, 0.85), "moos": (150 / 360, 0.5), "pflaume": (285 / 360, 0.6)}

for name, (hue, scale) in HUES.items():
    print(f'    # {name}')
    for mode, ref in (("light", NB_LIGHT), ("dark", NB_DARK)):
        cols = ramp(ref, hue, scale)
        print(f'    {mode}: ' + ", ".join(f'"{c}"' for c in cols))
