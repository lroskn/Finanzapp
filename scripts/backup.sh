#!/usr/bin/env bash
#
# Sichert Datenbank und Belegdateien nach $BACKUP_DIR (Default /backup).
# Für cron gedacht, z. B.:
#
#   17 3 * * *  /opt/finance/scripts/backup.sh >> /var/log/finance-backup.log 2>&1
#
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

BACKUP_DIR="${BACKUP_DIR:-/backup}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.prod.yml)

log() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
die() { printf '\033[1;31mFEHLER:\033[0m %s\n' "$*" >&2; exit 1; }

[[ -f .env ]] || die ".env fehlt."

# .env einlesen. set -a exportiert alles, was danach zugewiesen wird.
set -a
# shellcheck disable=SC1091
source .env
set +a

: "${POSTGRES_USER:?POSTGRES_USER nicht in .env}"
: "${POSTGRES_DB:?POSTGRES_DB nicht in .env}"

STAMP="$(date -u +%Y%m%d-%H%M%S)"
mkdir -p "$BACKUP_DIR"

DB_FILE="$BACKUP_DIR/finance-db-${STAMP}.sql.gz"
FILES_FILE="$BACKUP_DIR/finance-receipts-${STAMP}.tar.gz"

# Erst in .part schreiben und am Ende umbenennen. Ein abgebrochener Lauf
# hinterlässt sonst eine halbe Datei, die aussieht wie ein gültiges Backup —
# und das merkt man erst beim Restore.
cleanup_partial() {
  rm -f "${DB_FILE}.part" "${FILES_FILE}.part"
}
trap cleanup_partial EXIT

# --- Datenbank ----------------------------------------------------------------
log "pg_dump -> $DB_FILE"
# -T: kein TTY, sonst landen Steuerzeichen im Dump.
# Die Pipe steht unter "set -o pipefail": ein Fehler in pg_dump bricht ab,
# statt ein leeres gzip zu erzeugen.
"${COMPOSE[@]}" exec -T db \
  pg_dump --username="$POSTGRES_USER" --dbname="$POSTGRES_DB" --clean --if-exists \
  | gzip -9 > "${DB_FILE}.part"
mv "${DB_FILE}.part" "$DB_FILE"

# --- Belegdateien -------------------------------------------------------------
# Nur die Dateien, die die Retention noch nicht abgeräumt hat. Die
# OCR-Ergebnisse zu bereits gelöschten Bildern stecken im DB-Dump oben.
log "Belege -> $FILES_FILE"
"${COMPOSE[@]}" exec -T api tar -czf - -C /data receipts > "${FILES_FILE}.part"
mv "${FILES_FILE}.part" "$FILES_FILE"

trap - EXIT

# --- Alte Backups wegräumen ---------------------------------------------------
log "Backups älter als ${RETENTION_DAYS} Tage entfernen"
# -name eng gefasst, damit ein versehentlich falsch gesetztes BACKUP_DIR
# nicht beliebige Dateien mitnimmt.
deleted=$(find "$BACKUP_DIR" -maxdepth 1 -type f \
  \( -name 'finance-db-*.sql.gz' -o -name 'finance-receipts-*.tar.gz' \) \
  -mtime "+${RETENTION_DAYS}" -print -delete | wc -l)
log "${deleted} alte Datei(en) entfernt"

log "Backup fertig:"
ls -lh "$DB_FILE" "$FILES_FILE"
