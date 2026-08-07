"""Tesseract hinter dem gemeinsamen OCR-Vertrag.

Der Vertrag ist für alle vier Kandidaten derselbe:

    GET  /health          → {"ok": true, "model": "..."}
    POST /ocr  (image)    → {"words": [{"text", "quad", "conf"}], "ms", "model"}

``quad`` sind vier (x, y)-Punkte in Pixeln des übergebenen Bildes, ``conf``
liegt immer zwischen 0.0 und 1.0. Umgerechnet wird hier im Adapter, nicht im
Harness — sonst müsste das Messgerüst jede Engine kennen.
"""

from __future__ import annotations

import io
import time

import pytesseract
from fastapi import FastAPI, File, UploadFile
from PIL import Image

MODEL = "tesseract-5-deu"

# PSM 6 = "ein einheitlicher Textblock". Der Standard (3, automatische
# Segmentierung) sucht auf einem Bon eine Seitenstruktur, die es nicht gibt,
# und zerlegt die zweispaltige Artikel/Preis-Anordnung gern in Leseabschnitte,
# die die Zeilen quer durchschneiden.
CONFIG = "--oem 3 --psm 6"

app = FastAPI()


@app.get("/health")
def health() -> dict:
    return {"ok": True, "model": MODEL, "version": str(pytesseract.get_tesseract_version())}


@app.post("/ocr")
async def ocr(image: UploadFile = File(...)) -> dict:
    data = await image.read()
    started = time.perf_counter()

    with Image.open(io.BytesIO(data)) as im:
        result = pytesseract.image_to_data(
            im, lang="deu", config=CONFIG, output_type=pytesseract.Output.DICT
        )

    words = []
    for i, text in enumerate(result["text"]):
        if not text.strip():
            continue
        # conf ist -1 für Kästen ohne erkannten Text (Blöcke, Absätze, Zeilen).
        # Die kommen in derselben Liste und würden das Mittel nach unten ziehen.
        conf = float(result["conf"][i])
        if conf < 0:
            continue
        x, y = float(result["left"][i]), float(result["top"][i])
        w, h = float(result["width"][i]), float(result["height"][i])
        words.append(
            {
                "text": text,
                "quad": [[x, y], [x + w, y], [x + w, y + h], [x, y + h]],
                # Tesseract liefert 0–100, der Vertrag will 0.0–1.0.
                "conf": conf / 100.0,
            }
        )

    return {"words": words, "ms": int((time.perf_counter() - started) * 1000), "model": MODEL}
