#!/usr/bin/env bash
#
# Deployment auf dem LXC. Idempotent — mehrfaches Ausführen ist harmlos.
#
#   ./scripts/deploy.sh
#
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.prod.yml)
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:8000/health}"
HEALTH_RETRIES="${HEALTH_RETRIES:-30}"

log() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
die() { printf '\033[1;31mFEHLER:\033[0m %s\n' "$*" >&2; exit 1; }

[[ -f .env ]] || die ".env fehlt. Aus .env.example kopieren und ausfüllen."

# --- 1. Code holen ------------------------------------------------------------
log "Code aktualisieren"
# --ff-only: ein Merge-Commit soll nicht unbemerkt auf dem Server entstehen.
git pull --ff-only

# --- 2. Image bauen -----------------------------------------------------------
log "Image bauen"
"${COMPOSE[@]}" build

# --- 3. Datenbank hochfahren --------------------------------------------------
# Vor der Migration, und mit --wait, damit Alembic nicht gegen einen noch
# startenden Postgres läuft.
log "Datenbank starten"
"${COMPOSE[@]}" up -d --wait db

# --- 4. Migrationen -----------------------------------------------------------
# "run --rm" statt "exec": der api-Container muss dafür nicht schon laufen,
# und beim allerersten Deploy tut er das auch nicht.
log "Migrationen einspielen"
"${COMPOSE[@]}" run --rm --no-deps api alembic upgrade head

# --- 5. App starten -----------------------------------------------------------
log "App starten"
"${COMPOSE[@]}" up -d

# --- 6. Health-Check ----------------------------------------------------------
log "Auf /health warten (${HEALTH_RETRIES} Versuche)"
for attempt in $(seq 1 "$HEALTH_RETRIES"); do
  if curl -fsS --max-time 5 "$HEALTH_URL" >/dev/null 2>&1; then
    log "Gesund nach ${attempt} Versuch(en)"
    curl -fsS "$HEALTH_URL"; echo
    log "Deployment abgeschlossen"
    exit 0
  fi
  sleep 2
done

# Fehlschlag ist ein Fehlschlag: Logs zeigen und mit != 0 aussteigen, damit
# ein aufrufendes Skript oder ein Cron das mitbekommt.
printf '\n'
die "$HEALTH_URL antwortet nach $((HEALTH_RETRIES * 2))s nicht.
Letzte Logzeilen:
$("${COMPOSE[@]}" logs --tail=50 api 2>&1)"
