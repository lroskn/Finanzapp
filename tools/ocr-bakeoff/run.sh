#!/usr/bin/env bash
#
# Ein Messlauf für eine Engine.
#
#   ./run.sh tesseract
#   ./run.sh rapidocr --keep     # Image nach dem Lauf nicht löschen
#
# Ohne --keep wird das Engine-Image am Ende entfernt. Das ist kein Aufräumen
# aus Ordnungsliebe: der LXC hat 16 GB Platte, und PaddleOCR und docTR bringen
# jeweils mehrere GB mit. Zwei davon gleichzeitig passen nicht.

set -euo pipefail

ENGINE="${1:?Aufruf: ./run.sh <tesseract|rapidocr|paddleocr|doctr> [--keep]}"
KEEP="${2:-}"

cd "$(dirname "$0")"
export ENGINE

# docTR hat kein eigenes Verzeichnis unter engines/: es ist die gewählte Engine
# und steht als Produktions-Service in ../../ocr. Ein zweites Abbild davon würde
# driften, und dann verglichen Nachläufe etwas anderes, als im Betrieb läuft.
if [[ "$ENGINE" == "doctr" ]]; then
  ENGINE_CONTEXT="../../ocr"
elif [[ -d "engines/$ENGINE" ]]; then
  ENGINE_CONTEXT="./engines/$ENGINE"
else
  echo "Unbekannte Engine: $ENGINE (erwartet ein Verzeichnis unter engines/)" >&2
  exit 1
fi
export ENGINE_CONTEXT

compose() { docker compose -f compose.yml "$@"; }

cleanup() {
  compose down --remove-orphans >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "=== $ENGINE: bauen ==="
compose build engine harness

# Installationsgröße — eine der vier Messgrößen. Gemessen, nicht geschätzt.
#
# Bewusst NICHT über 'docker image inspect --format {{.Size}}': unter dem
# containerd-Image-Store zählt das Feld nur einen Teil der Schichten und meldete
# für PaddleOCR 613 MB, wo real 2,62 GB auf der Platte lagen. 'docker images'
# zeigt denselben Wert wie 'docker system df' und ist damit der ehrliche.
SIZE=$(docker images --format '{{.Size}}' "bakeoff-$ENGINE" | head -1)
echo "Image-Größe: ${SIZE}"

echo "=== $ENGINE: starten ==="
# Kaltstart ab dem Startbefehl, nicht ab dem ersten Anklopfen des Harness:
# wenn der Harness-Container hochgekommen ist, hat die Engine ihre Modelle
# längst geladen, und die Messung im Harness liefert stur 0,0 s.
START=$(date +%s.%N)
compose up -d engine

# Aus dem Container heraus pollen — der Engine-Port ist bewusst nicht auf den
# Host veröffentlicht, er hat dort nichts zu suchen.
until compose exec -T engine python -c \
    "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health')" \
    >/dev/null 2>&1; do
  if ! compose ps engine --status running --quiet | grep -q .; then
    echo "Engine-Container ist gestorben:" >&2
    compose logs --tail 40 engine >&2
    exit 1
  fi
  sleep 1
done
COLD=$(python3 -c "import sys; print(round(float(sys.argv[2]) - float(sys.argv[1]), 1))" \
       "$START" "$(date +%s.%N)")
echo "Kaltstart: ${COLD} s"

echo "=== $ENGINE: messen ==="
# --no-TTY, damit die Ausgabe auch in einer Pipe zeilenweise ankommt.
compose run --rm --no-TTY harness

# RAM-Spitze aus cgroup v2. Muss ausgelesen werden, solange der Container noch
# läuft — nach 'down' ist die Datei weg. Kein harter Fehler, wenn die Datei
# fehlt: unter cgroup v1 heißt sie anders, und dann fehlt eben diese eine Zahl.
PEAK=$(compose exec -T engine cat /sys/fs/cgroup/memory.peak 2>/dev/null || echo "")
if [[ -n "$PEAK" ]]; then
  echo "RAM-Spitze: $(( PEAK / 1000000 )) MB"
else
  echo "RAM-Spitze: nicht auslesbar (kein cgroup v2 memory.peak)"
  PEAK=0
fi

# Größe und Spitze ins Ergebnis nachtragen — das Harness kann beides nicht
# sehen, es läuft in einem anderen Container.
python3 - "$ENGINE" "$SIZE" "$PEAK" "$COLD" <<'PY'
import json, re, sys
from pathlib import Path

UNITS = {"B": 1e-6, "KB": 1e-3, "MB": 1.0, "GB": 1e3, "TB": 1e6}


def to_mb(text: str) -> float:
    """'2.62GB' → 2620.0. Docker rechnet dezimal, nicht binär."""
    m = re.fullmatch(r"\s*([\d.]+)\s*([KMGT]?B)\s*", text, re.IGNORECASE)
    if not m:
        raise ValueError(f"Unverständliche Image-Größe: {text!r}")
    return round(float(m.group(1)) * UNITS[m.group(2).upper()], 1)


engine, size, peak, cold = sys.argv[1], sys.argv[2], int(sys.argv[3]), float(sys.argv[4])
path = Path("results") / f"{engine}.json"
data = json.loads(path.read_text(encoding="utf-8"))
data["image_size_mb"] = to_mb(size)
data["ram_peak_mb"] = round(peak / 1e6, 1) if peak else None
data["cold_start_s"] = cold
path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
print(f"Ergebnis ergänzt: {path}")
PY

compose down --remove-orphans

if [[ "$KEEP" != "--keep" ]]; then
  echo "=== $ENGINE: Image entfernen (Platte) ==="
  docker image rm "bakeoff-$ENGINE" >/dev/null
  # -a, nicht nur die verwaisten Einträge: der Build-Cache ist hier der stille
  # Fresser. Er wuchs auf mehrere GB, während 'docker images' harmlos aussah,
  # und hat einen PaddleOCR-Lauf mit "no space left on device" beendet.
  # Preis: der nächste Build lädt Pakete und Modelle neu.
  docker builder prune -af >/dev/null
  df -h / | tail -1
fi
