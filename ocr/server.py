"""OCR-Service: Belegbild rein, Wörter mit Ort und Konfidenz raus.

Eigener Container, kein Import in die FastAPI-App — Torch hat im
Dependency-Baum der Anwendung nichts verloren. Die App kennt nur ``OCR_URL``.

    GET  /health         → {"ok": true, "model": "..."}
    POST /ocr  (image)   → {"words": [...], "width", "height",
                            "rotation_deg", "ms", "model", "mean_conf"}

Der Vertrag ist derselbe, den die vier Bake-off-Kandidaten sprachen. Ein
Engine-Wechsel bleibt damit ein Austausch dieses Containers — siehe
tools/ocr-bakeoff/README.md.

Gewählt wurde docTR nach Messung: 18 von 19 Preiszeilen auf drei echten Bons,
gegen 14 bei RapidOCR und PaddleOCR und 9 bei Tesseract.
"""

from __future__ import annotations

import io
import os
import time

import numpy as np
from doctr.models import ocr_predictor
from fastapi import FastAPI, File, Form, UploadFile
from PIL import Image

from preprocess import ROTATIONS, enhance, load_gray, rotate, to_png

MODEL = "doctr-0.10.0-db_resnet50+crnn_vgg16_bn"

# Unterhalb dieser mittleren Konfidenz gilt die Ausrichtung als fraglich und die
# übrigen drei Winkel werden probiert.
#
# Gemessen liegt docTR bei richtiger Ausrichtung auf 0,77–0,83 und bei falscher
# auf 0,42–0,60 — 0,70 trennt das sauber. Aber das sind **drei Bons**, also eine
# dünne Grundlage; deshalb über die Umgebung einstellbar. 0 schaltet die
# Rückfallebene ab, 1 dreht immer alle vier durch.
CONF_THRESHOLD = float(os.environ.get("OCR_CONF_THRESHOLD", "0.70"))

# Beim Import, nicht pro Aufruf: das Laden der Torch-Gewichte dauert rund acht
# Sekunden und gehört in den Kaltstart des Containers.
model = ocr_predictor(pretrained=True)

app = FastAPI(title="Beleg-OCR")


@app.get("/health")
def health() -> dict:
    return {"ok": True, "model": MODEL, "conf_threshold": CONF_THRESHOLD}


def _mean_conf(words: list[dict]) -> float:
    """Nach Textlänge gewichtet — wie ``OCRPage.mean_conf`` in der App.

    Ungewichtet würde ein einzelnes sicher erkanntes Satzzeichen genauso zählen
    wie eine ganze Artikelbezeichnung.
    """
    total = sum(len(w["text"]) for w in words)
    if total == 0:
        return 0.0
    return sum(w["conf"] * len(w["text"]) for w in words) / total


def _recognize(png: bytes) -> list[dict]:
    """Ein vorverarbeitetes PNG durch docTR.

    docTR hat eine eigene Hierarchie aus Blöcken, Zeilen und Wörtern. Sie wird
    hier auf die Wortebene eingeebnet: die Zeilenstruktur baut der Parser
    später aus der Geometrie neu auf, damit er nicht an docTRs Segmentierung
    hängt und ein Engine-Wechsel ihn nicht mitreißt.
    """
    with Image.open(io.BytesIO(png)) as im:
        array = np.array(im.convert("RGB"))
    height, width = array.shape[:2]

    result = model([array])

    words: list[dict] = []
    for page in result.pages:
        for block in page.blocks:
            for line in block.lines:
                for word in line.words:
                    if not str(word.value).strip():
                        continue
                    # geometry ist ((xmin, ymin), (xmax, ymax)), relativ 0..1.
                    (x0, y0), (x1, y1) = word.geometry
                    px0, py0 = x0 * width, y0 * height
                    px1, py1 = x1 * width, y1 * height
                    words.append(
                        {
                            "text": str(word.value),
                            "quad": [[px0, py0], [px1, py0], [px1, py1], [px0, py1]],
                            "conf": float(word.confidence),
                        }
                    )
    return words


@app.post("/ocr")
async def ocr(
    image: UploadFile = File(...),
    preprocess: bool = Form(True),
) -> dict:
    """Belegbild erkennen.

    ``preprocess=false`` überspringt die Bildkette — das nutzt das Bake-off-
    Harness, das für alle Engines identisch selbst vorverarbeitet. Im Betrieb
    bleibt es an.
    """
    data = await image.read()
    started = time.perf_counter()

    if not preprocess:
        words = _recognize(data)
        with Image.open(io.BytesIO(data)) as im:
            width, height = im.size
        return {
            "words": words,
            "width": width,
            "height": height,
            "rotation_deg": 0,
            "mean_conf": round(_mean_conf(words), 4),
            "ms": int((time.perf_counter() - started) * 1000),
            "model": MODEL,
        }

    # Einmal aufbereiten, dann nur noch drehen: Laden, Skalieren und CLAHE sind
    # winkelunabhängig und müssen für eine Rückfallebene nicht wiederholt werden.
    base = enhance(load_gray(data))

    best_deg = 0
    best_words = _recognize(to_png(base))
    best_conf = _mean_conf(best_words)

    if best_conf < CONF_THRESHOLD:
        # Die Ausrichtung ist fraglich. Alle bisher hochgeladenen Bons tragen
        # ein EXIF-Orientierungs-Tag und brauchen das hier nie — Screenshots und
        # umgespeicherte Dateien haben keines.
        for deg in ROTATIONS:
            if deg == 0:
                continue
            words = _recognize(to_png(rotate(base, deg)))
            conf = _mean_conf(words)
            if conf > best_conf:
                best_deg, best_words, best_conf = deg, words, conf

    rotated = rotate(base, best_deg)
    height, width = rotated.shape[:2]

    return {
        "words": best_words,
        "width": width,
        "height": height,
        "rotation_deg": best_deg,
        "mean_conf": round(best_conf, 4),
        "ms": int((time.perf_counter() - started) * 1000),
        "model": MODEL,
    }
