"""Treiber: schickt jeden Testbon in jeder Drehung an eine Engine und wertet aus.

Aufruf im Harness-Container, eine Engine pro Lauf:

    OCR_URL=http://tesseract:8080 ENGINE=tesseract python -m harness.run

Ergebnis landet als JSON unter ``results/<engine>.json``.

Zur Auswahl der Drehung: gewertet wird die mit der **höchsten Konfidenz**, nicht
die mit den meisten Treffern. Nach den Treffern zu wählen hieße, der Engine ein
Orakel zu geben, das sie im Betrieb nicht hat — dort gibt es keine Ground Truth.
Was die Trefferwahl ergeben *hätte*, steht trotzdem im Ergebnis: geht beides
auseinander, taugt die Konfidenz nicht als Auswahlkriterium, und das ist ein
Befund über die Engine.
"""

from __future__ import annotations

import json
import os
import statistics
import sys
import time
from pathlib import Path

import httpx

from app.ocr.base import OCRPage, OCRWord
from harness.metric import GroundTruth, Score, load_groundtruth, score_page
from ocr.preprocess import ROTATIONS, png_size, prepare

RECEIPTS = Path(os.environ.get("RECEIPTS_DIR", "/data/receipts"))
GROUNDTRUTH = Path(os.environ.get("GROUNDTRUTH_DIR", "/harness/groundtruth"))
RESULTS = Path(os.environ.get("RESULTS_DIR", "/harness/results"))

# Großzügig: ein Kaltstart mit Modell-Laden auf vier Kernen darf dauern. Der
# Timeout soll eine hängende Engine abfangen, nicht eine langsame bewerten.
TIMEOUT = httpx.Timeout(300.0)


def wait_ready(client: httpx.Client, limit_s: float = 600.0) -> float:
    """Warten, bis die Engine antwortet — und die Dauer als Kaltstart melden.

    Das ist eine der vier Messgrößen: eine Engine, die zwei Minuten Modelle
    lädt, ist als BackgroundTask im API-Prozess unbrauchbar und muss als
    eigener, dauerhaft laufender Service stehen. Deshalb hier gemessen statt
    per Compose-Healthcheck weggewartet.
    """
    started = time.perf_counter()
    while True:
        try:
            client.get("/health", timeout=5.0).raise_for_status()
            return time.perf_counter() - started
        except Exception:  # noqa: BLE001 - Verbindung abgelehnt, Start läuft noch
            if time.perf_counter() - started > limit_s:
                raise
            time.sleep(1.0)


def find_image(sha256: str) -> Path:
    """Belegbild zu einem Hash finden.

    Der Dateiname **ist** der sha256 — dasselbe Feld, das in
    ``attachments.sha256`` und als ``external_id`` der Buchung steht. Die
    Endung variiert (.jpg/.jpeg), deshalb der Glob.
    """
    hits = sorted(RECEIPTS.rglob(f"{sha256}.*"))
    if not hits:
        raise FileNotFoundError(f"Kein Belegbild für {sha256} unter {RECEIPTS}")
    return hits[0]


def call_engine(
    client: httpx.Client, png: bytes, deg: int, model_hint: str
) -> tuple[OCRPage, float]:
    """Ein Bild an die Engine, Antwort in eine ``OCRPage``.

    Gemessen wird die Wanduhrzeit des Aufrufs, nicht das ``ms`` der Engine:
    Serialisierung der Kästen gehört zu den Kosten dazu, und die unterscheidet
    sich zwischen den Kandidaten erheblich.
    """
    started = time.perf_counter()
    response = client.post(
        "/ocr",
        files={"image": (f"rot{deg}.png", png, "image/png")},
        # Der Produktions-Service bereitet Bilder sonst selbst auf. Hier muss er
        # das lassen: im Bake-off verarbeitet das Harness für **alle** Engines
        # identisch vor, sonst misst der Vergleich die Vorverarbeitung. Die
        # übrigen Kandidaten kennen das Feld nicht und ignorieren es.
        data={"preprocess": "false"},
    )
    response.raise_for_status()
    elapsed_ms = (time.perf_counter() - started) * 1000

    payload = response.json()
    width, height = png_size(png)
    page = OCRPage(
        words=tuple(OCRWord.from_raw(w) for w in payload["words"]),
        width=width,
        height=height,
        model=payload.get("model") or model_hint,
        rotation_deg=deg,
        ms=int(payload.get("ms", 0)),
    )
    return page, elapsed_ms


def run_receipt(client: httpx.Client, gt: GroundTruth, engine: str) -> dict:
    image = find_image(gt.sha256)
    variants = prepare(image)

    per_rotation: dict[int, tuple[OCRPage, Score, float]] = {}
    for deg in ROTATIONS:
        page, elapsed_ms = call_engine(client, variants[deg], deg, engine)
        per_rotation[deg] = (page, score_page(page, gt), elapsed_ms)

    # Auswahl wie im Betrieb: höchste Konfidenz.
    chosen_deg = max(ROTATIONS, key=lambda d: per_rotation[d][0].mean_conf)
    # Diagnose: was die Auswahl nach Treffern ergeben hätte.
    best_deg = max(ROTATIONS, key=lambda d: per_rotation[d][1].hits)

    chosen_page, chosen_score, _ = per_rotation[chosen_deg]

    return {
        "sha256": gt.sha256,
        "merchant": gt.merchant,
        "image": image.name,
        "chosen_deg": chosen_deg,
        "chosen_conf": round(chosen_page.mean_conf, 4),
        "best_possible_deg": best_deg,
        "hits": chosen_score.hits,
        "hits_best_possible": per_rotation[best_deg][1].hits,
        "total": chosen_score.total,
        "mean_name_ratio": round(chosen_score.mean_name_ratio, 3),
        "words": len(chosen_page.words),
        "ms_per_rotation": {str(d): round(per_rotation[d][2], 1) for d in ROTATIONS},
        "conf_per_rotation": {
            str(d): round(per_rotation[d][0].mean_conf, 4) for d in ROTATIONS
        },
        "hits_per_rotation": {str(d): per_rotation[d][1].hits for d in ROTATIONS},
        # Auch die Namensähnlichkeit pro Drehung, nicht nur für die gewählte:
        # sonst steht bei einer Engine, deren Konfidenz die falsche Drehung
        # wählt, die Namensqualität einer Fehlerkennung in der Tabelle.
        "name_ratio_per_rotation": {
            str(d): round(per_rotation[d][1].mean_name_ratio, 3) for d in ROTATIONS
        },
        # Zeile für Zeile mitschreiben: eine Trefferquote ohne die zugeordneten
        # Zeilen lässt nicht erkennen, ob ein Treffer echt war oder ein
        # Zahlendreher im Bon-Fuß zufällig gepasst hat.
        "lines": [
            {
                "erwartet": m.gt_line.raw_name,
                "cent": m.gt_line.price_cents,
                "gefunden": m.row_text,
                "ratio": round(m.name_ratio, 3),
            }
            for m in chosen_score.matches
        ],
    }


def main() -> int:
    engine = os.environ.get("ENGINE", "unknown")
    base_url = os.environ["OCR_URL"]

    truths = load_groundtruth(GROUNDTRUTH)
    print(f"Ground Truth: {len(truths)} Bons, "
          f"{sum(len(t.lines) for t in truths)} Preiszeilen — Summenprobe bestanden")

    with httpx.Client(base_url=base_url, timeout=TIMEOUT) as client:
        started = time.perf_counter()
        ready_s = wait_ready(client)
        print(f"{engine} bereit nach {ready_s:.1f} s")

        receipts = []
        for gt in truths:
            result = run_receipt(client, gt, engine)
            receipts.append(result)
            print(
                f"  {result['merchant']:<10} {result['hits']:>2}/{result['total']:<2} "
                f"Treffer  Drehung {result['chosen_deg']:>3}° "
                f"(beste wäre {result['best_possible_deg']:>3}° mit "
                f"{result['hits_best_possible']}) "
                f"Name {result['mean_name_ratio']:.2f}"
            )
        wall_s = time.perf_counter() - started

    hits = sum(r["hits"] for r in receipts)
    total = sum(r["total"] for r in receipts)
    warm_ms = [ms for r in receipts for ms in r["ms_per_rotation"].values()]

    summary = {
        "engine": engine,
        "hits": hits,
        "total": total,
        "rate": round(hits / total, 3) if total else 0.0,
        "hits_best_possible": sum(r["hits_best_possible"] for r in receipts),
        # Die betrieblich relevante Zahl: 0° ist das, was nach dem
        # EXIF-Ausrichten herauskommt, und alle drei Testfotos tragen das
        # Orientierungs-Tag. Getrennt von 'hits' ausgewiesen, weil die
        # Konfidenzauswahl nicht bei jeder Engine funktioniert.
        "hits_at_0deg": sum(r["hits_per_rotation"]["0"] for r in receipts),
        "name_ratio_at_0deg": round(
            statistics.mean([r["name_ratio_per_rotation"]["0"] for r in receipts]), 3
        ),
        "mean_name_ratio": round(
            statistics.mean([r["mean_name_ratio"] for r in receipts]), 3
        ),
        # Der erste Aufruf enthält bei manchen Engines noch das Laden der
        # Modelle in den Cache, deshalb getrennt vom Median ausgewiesen.
        "first_call_ms": round(warm_ms[0], 1),
        "median_ms_per_call": round(statistics.median(warm_ms), 1),
        # Nicht der Kaltstart: wenn das Harness startet, läuft die Engine schon
        # eine Weile. Der echte Kaltstart wird in run.sh gemessen, ab dem
        # Startbefehl für den Container. Dieser Wert bleibt nur als Hinweis
        # darauf, ob die Engine beim Anklopfen noch nicht bereit war.
        "harness_wait_s": round(ready_s, 1),
        "wall_s": round(wall_s, 1),
        "receipts": receipts,
    }

    RESULTS.mkdir(parents=True, exist_ok=True)
    out = RESULTS / f"{engine}.json"
    out.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    print(
        f"\n{engine}: {hits}/{total} Preiszeilen ({summary['rate']:.0%}), "
        f"bestmöglich {summary['hits_best_possible']}/{total}, "
        f"Median {summary['median_ms_per_call']:.0f} ms/Aufruf → {out}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
