#!/usr/bin/env python3
"""Stellt die Ergebnisse aller gelaufenen Engines nebeneinander.

    python3 compare.py

Liest ``results/*.json``. Läuft auf dem Host mit System-Python, ohne
Abhängigkeiten — es soll nach dem letzten Messlauf keinen Container mehr
brauchen, um die Tabelle zu sehen.

Drei Trefferspalten, weil sie drei verschiedene Fragen beantworten:

* ``@0°``   — was die Engine bei korrekt ausgerichtetem Bild erkennt. Das ist
              die betrieblich relevante Zahl: alle drei Testfotos tragen ein
              EXIF-Orientierungs-Tag, die Vorverarbeitung richtet danach aus.
* ``Konf.`` — was herauskommt, wenn die Drehung nach der Engine-Konfidenz
              gewählt wird. Weicht das von ``@0°`` ab, taugt die Konfidenz
              dieser Engine nicht als Auswahlkriterium.
* ``best.`` — die Obergrenze über alle vier Drehungen. Nur Diagnose: im Betrieb
              gibt es keine Ground Truth, die sie erreichbar macht.
"""

from __future__ import annotations

import json
from pathlib import Path

RESULTS = Path(__file__).parent / "results"


def hits_at_zero(run: dict) -> int:
    """Treffer bei 0°, notfalls aus den Einzelbons nachgerechnet.

    Ältere Ergebnisdateien haben das Feld noch nicht; die Rohdaten pro Bon
    enthalten es aber immer. So bleiben Läufe von vor der Feldergänzung
    vergleichbar, ohne sie zu wiederholen.
    """
    if "hits_at_0deg" in run:
        return run["hits_at_0deg"]
    return sum(r["hits_per_rotation"]["0"] for r in run["receipts"])


def name_ratio(run: dict) -> float:
    """Namensähnlichkeit bei 0° — passend zur Trefferspalte @0°.

    Der Wert aus dem Lauf selbst gehört zur konfidenzgewählten Drehung; bei
    einer Engine, deren Konfidenz danebengreift, stünde dort die Namensqualität
    einer Fehlerkennung.
    """
    if "name_ratio_at_0deg" in run:
        return run["name_ratio_at_0deg"]
    per = [r.get("name_ratio_per_rotation", {}).get("0") for r in run["receipts"]]
    per = [x for x in per if x is not None]
    return sum(per) / len(per) if per else run["mean_name_ratio"]


def fmt(value: object, suffix: str = "") -> str:
    return "—" if value is None else f"{value}{suffix}"


def main() -> None:
    runs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(RESULTS.glob("*.json"))]
    if not runs:
        print(f"Keine Ergebnisse unter {RESULTS} — erst ./run.sh <engine> laufen lassen.")
        return

    total = runs[0]["total"]
    runs.sort(key=hits_at_zero, reverse=True)

    columns = (
        f"{'Engine':<11} {'@0°':>6} {'Konf.':>6} {'best.':>6} {'Name':>5} "
        f"{'Image':>8} {'RAM':>8} {'Start':>7} {'ms/Bild':>8}"
    )
    print(columns)
    print("-" * len(columns))

    for run in runs:
        # Die Brüche vorher bauen: verschachtelte gleichartige Anführungszeichen
        # in f-Strings gehen erst ab Python 3.12, und dieses Skript soll mit dem
        # System-Python des LXC (3.11) laufen.
        at0 = f"{hits_at_zero(run)}/{total}"
        by_conf = f"{run['hits']}/{total}"
        best = f"{run['hits_best_possible']}/{total}"
        print(
            f"{run['engine']:<11} "
            f"{at0:>6} "
            f"{by_conf:>6} "
            f"{best:>6} "
            f"{name_ratio(run):>5.2f} "
            f"{fmt(run.get('image_size_mb'), ' MB'):>8} "
            f"{fmt(run.get('ram_peak_mb'), ' MB'):>8} "
            f"{fmt(run.get('cold_start_s'), ' s'):>7} "
            f"{run['median_ms_per_call']:>8.0f}"
        )

    # Bonzahl aus den Daten, nicht fest verdrahtet: der Satz wächst mit jedem
    # gebuchten Beleg (export_groundtruth.py), und eine veraltete Zahl im Fuß
    # der Tabelle ist genau die Sorte Fehler, die niemand nachprüft.
    bons = len(runs[0]["receipts"])
    print()
    print(f"Nenner: {total} Preiszeilen aus {bons} Bons. Zeilen eines Bons hängen")
    print("zusammen — die trennende Einheit ist der Bon, nicht die Zeile.")


if __name__ == "__main__":
    main()
