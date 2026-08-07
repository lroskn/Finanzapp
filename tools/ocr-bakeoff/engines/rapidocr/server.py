"""RapidOCR hinter dem gemeinsamen OCR-Vertrag.

Liefert **Textzeilen**, keine einzelnen Wörter — der Detektor findet Zeilen-
kästen, der Erkenner liest sie am Stück. Das ist gegenüber Tesseract eine
andere Stückelung und ausdrücklich erlaubt: der Zeilengrupperer im Harness
arbeitet über die Geometrie, nicht über die Stückelung.
"""

from __future__ import annotations

import io
import time

import numpy as np
from fastapi import FastAPI, File, UploadFile
from PIL import Image
from rapidocr_onnxruntime import RapidOCR

MODEL = "rapidocr-onnxruntime-1.4.4"

# Einmal beim Import, nicht pro Aufruf: das Laden der ONNX-Sitzungen ist der
# teure Teil und gehört in den Kaltstart, nicht in jede Anfrage.
engine = RapidOCR()

app = FastAPI()


@app.get("/health")
def health() -> dict:
    return {"ok": True, "model": MODEL}


@app.post("/ocr")
async def ocr(image: UploadFile = File(...)) -> dict:
    data = await image.read()
    started = time.perf_counter()

    with Image.open(io.BytesIO(data)) as im:
        # Das Harness schickt Graustufen; die Detektor-Vorverarbeitung erwartet
        # drei Kanäle. Die Umwandlung hier statt im Harness, damit alle Engines
        # dasselbe Eingangsbild bekommen.
        array = np.array(im.convert("RGB"))

    result, _ = engine(array)

    words = []
    for box, text, score in result or []:
        if not str(text).strip():
            continue
        words.append(
            {
                "text": str(text),
                "quad": [[float(p[0]), float(p[1])] for p in box],
                # Liegt bereits zwischen 0 und 1.
                "conf": float(score),
            }
        )

    return {"words": words, "ms": int((time.perf_counter() - started) * 1000), "model": MODEL}
