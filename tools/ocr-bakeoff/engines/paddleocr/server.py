"""PaddleOCR hinter dem gemeinsamen OCR-Vertrag.

Liefert wie RapidOCR ganze Textzeilen. Die Zeilenorientierung ist der
180°-Klassifikator der PP-OCR-Familie — er dreht einzelne Zeilenausschnitte,
nicht das Bild, und ersetzt den Vier-Winkel-Durchlauf des Harness deshalb nicht.

Der Adapter bedient beide API-Generationen: 3.x kennt ``predict()`` und gibt
Ergebnisse spaltenweise zurück (``rec_texts``, ``rec_scores``, ``rec_polys``),
2.x kennt ``ocr()`` und gibt sie zeilenweise verschachtelt zurück. Welche
Version am Ende bleibt, ist eine Frage des Bauens und nicht der Erkennung —
und der Vertrag nach außen ist in beiden Fällen derselbe.
"""

from __future__ import annotations

import io
import time

import numpy as np
from fastapi import FastAPI, File, UploadFile
from paddleocr import PaddleOCR
from PIL import Image

MODEL = "paddleocr-3.0.0-german"


def _build() -> PaddleOCR:
    # Dokument-Entzerrung und Seitenrotation ausdrücklich aus: beides ist eine
    # zweite Vorverarbeitung, und die soll für alle Kandidaten identisch im
    # Harness passieren, nicht engine-intern und nur bei einem von vieren.
    try:
        return PaddleOCR(
            lang="german",
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=True,
        )
    except TypeError:
        # 2.x-Signatur.
        return PaddleOCR(use_angle_cls=True, lang="german", show_log=False)


engine = _build()

app = FastAPI()


@app.get("/health")
def health() -> dict:
    return {"ok": True, "model": MODEL}


def _extract(result) -> list[dict]:
    words: list[dict] = []
    for page in result or []:
        # 3.x: ein Result-Objekt mit parallelen Listen.
        texts = page.get("rec_texts") if hasattr(page, "get") else None
        if texts is not None:
            scores = page.get("rec_scores") or []
            polys = page.get("rec_polys")
            if polys is None:
                polys = page.get("dt_polys")
            for text, score, poly in zip(texts, scores, polys or []):
                if not str(text).strip():
                    continue
                words.append(
                    {
                        "text": str(text),
                        "quad": [[float(p[0]), float(p[1])] for p in poly],
                        "conf": float(score),
                    }
                )
            continue

        # 2.x: [[box, (text, score)], ...]
        for entry in page or []:
            box, (text, score) = entry[0], entry[1]
            if not str(text).strip():
                continue
            words.append(
                {
                    "text": str(text),
                    "quad": [[float(p[0]), float(p[1])] for p in box],
                    "conf": float(score),
                }
            )
    return words


@app.post("/ocr")
async def ocr(image: UploadFile = File(...)) -> dict:
    data = await image.read()
    started = time.perf_counter()

    with Image.open(io.BytesIO(data)) as im:
        array = np.array(im.convert("RGB"))

    if hasattr(engine, "predict"):
        result = engine.predict(array)
    else:
        result = engine.ocr(array, cls=True)

    words = _extract(result)
    return {"words": words, "ms": int((time.perf_counter() - started) * 1000), "model": MODEL}
