"""Bildvorverarbeitung für die Belegerkennung.

Die **einzige** Stelle, an der ein Belegbild für die Erkennung aufbereitet
wird — dieselbe Regel wie bei ``app/services/aliases.py:normalize()``. Eine
zweite Kopie driftet unbemerkt, und dann misst der Bake-off etwas anderes, als
im Betrieb läuft.

Liegt bewusst hier und nicht in ``app/``: die Anwendung soll opencv und numpy
nicht im Dependency-Baum haben. Der OCR-Container hat beides ohnehin, und
Entzerren, Skalieren und Kontrast sind Teil von „OCR machen", nicht von
„Belege verwalten". Das Harness unter ``tools/ocr-bakeoff/`` importiert diese
Datei über den Repo-Mount.

Bewusst **ohne** perspektivische Entzerrung. Die Testbons sind nicht schief
fotografiert, sondern zerknittert — Faltenschatten queren die Preisspalte. Ein
Vier-Punkt-Warp begradigt Perspektive, nicht Knitter; gegen ungleichmäßige
Ausleuchtung hilft das lokale CLAHE weiter unten deutlich mehr. Gemessen reicht
die Kette ohne Warp für 18 von 19 Preiszeilen.
"""

from __future__ import annotations

import io
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

# Lange Kante nach der Skalierung. Darunter zerfallen die kleinen Ziffern der
# Preisspalte, darüber kostet jede Engine unnötig Laufzeit und RAM.
LONG_EDGE = 1800

# Alle vier rechten Winkel. Alle drei Testfotos liegen quer — so hält man ein
# Handy über einen langen Bon. Jede Engine bekommt dieselben vier Chancen;
# welche gewertet wird, entscheidet die Konfidenz, nicht die Ground Truth.
ROTATIONS = (0, 90, 180, 270)

_CV2_ROTATE = {
    90: cv2.ROTATE_90_CLOCKWISE,
    180: cv2.ROTATE_180,
    270: cv2.ROTATE_90_COUNTERCLOCKWISE,
}


def load_gray(source: Path | bytes) -> np.ndarray:
    """Datei oder Bytes → Graustufenbild, EXIF angewandt, herunterskaliert.

    Der EXIF-Schritt läuft über Pillow, weil ``cv2.imread`` das Orientierungs-
    Tag ignoriert: ein Handyfoto käme dann um 90° gedreht herein, ohne dass man
    es dem Array ansieht. Alle bisher hochgeladenen Bons tragen
    ``Orientation=6`` — ohne diesen Schritt sieht die Engine sie quer.
    """
    handle = io.BytesIO(source) if isinstance(source, bytes) else source
    with Image.open(handle) as im:
        im = ImageOps.exif_transpose(im)
        im = im.convert("L")
        gray = np.array(im)

    h, w = gray.shape[:2]
    scale = LONG_EDGE / max(h, w)
    if scale < 1.0:
        # INTER_AREA ist die richtige Wahl beim Verkleinern: mittelt über den
        # wegfallenden Bereich, statt zu picken, und lässt dünne Thermodruck-
        # Striche nicht zwischen den Abtastpunkten verschwinden.
        gray = cv2.resize(gray, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA)
    return gray


def enhance(gray: np.ndarray) -> np.ndarray:
    """Kontrast lokal anheben.

    CLAHE statt globaler Histogrammspreizung: auf den Testbons ist eine Bildhälfte
    im Schatten und die andere überstrahlt. Ein globaler Ausgleich richtet sich
    nach dem Durchschnitt und lässt genau die dunkle Hälfte unlesbar.

    Bewusst **keine** Binarisierung. Auf dem Five-Guys-Bon liegen graue
    Wasserzeichen-Logos hinter dem Text und der Durchdruck der Rückseite ist
    sichtbar; jeder Schwellwert hebt beides auf dieselbe Stufe wie die Schrift.
    Die Erkenner der Kandidaten arbeiten ohnehin alle auf Graustufen.
    """
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    return clahe.apply(gray)


def rotate(img: np.ndarray, deg: int) -> np.ndarray:
    if deg == 0:
        return img
    return cv2.rotate(img, _CV2_ROTATE[deg])


def to_png(img: np.ndarray) -> bytes:
    """PNG, nicht JPEG: verlustfrei.

    Die Vorlage ist bereits ein JPEG-Foto. Ein zweiter verlustbehafteter
    Durchgang legt Blockartefakte genau auf die Kanten dünner Ziffern — und
    zwar für jede Engine anders sichtbar, was den Vergleich verrauschen würde.
    """
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise RuntimeError("PNG-Kodierung fehlgeschlagen")
    return buf.tobytes()


def prepare(source: Path | bytes) -> dict[int, bytes]:
    """Ein Belegfoto → vier PNG-Varianten, nach Drehwinkel.

    Für den Bake-off, wo jede Engine dieselben vier Chancen bekommen soll. Im
    Betrieb reicht ``prepare_one(source, 0)``, weil EXIF die Ausrichtung schon
    trägt — die anderen Winkel sind dort nur Rückfallebene.
    """
    base = enhance(load_gray(source))
    return {deg: to_png(rotate(base, deg)) for deg in ROTATIONS}


def prepare_one(source: Path | bytes, deg: int = 0) -> bytes:
    """Ein Belegfoto → genau eine PNG-Variante."""
    return to_png(rotate(enhance(load_gray(source)), deg))


def png_size(data: bytes) -> tuple[int, int]:
    """(width, height) eines PNG, ohne es zu dekodieren."""
    with Image.open(io.BytesIO(data)) as im:
        return im.width, im.height
