# CLAUDE.md — Finanz-App

Selbstgehostete Finanz-/Ausgaben-App. Läuft in einem Debian-LXC auf Proxmox,
Zugriff ausschließlich über Tailscale. Kein öffentlicher Reverse Proxy.

## Überblick

Eine FastAPI-Anwendung mit Postgres-Backend, die manuelle Ausgaben erfasst und
Belegbilder entgegennimmt. Die OCR-Verarbeitung ist bewusst nur als Interface
angelegt (`app/ocr/base.py`) — die echte Implementierung kommt später und wird
über die bestehende BackgroundTask-Kette eingehängt.

## Stack

| Bereich       | Wahl                                          |
| ------------- | --------------------------------------------- |
| Sprache       | Python 3.12                                   |
| Web           | FastAPI + Uvicorn                             |
| ORM           | SQLAlchemy 2.0 (async, `asyncpg`)             |
| Migrationen   | Alembic (async `env.py`)                      |
| DB            | Postgres 16 (Docker, named volume)            |
| Pakete        | `uv`                                          |
| Templates     | Jinja2, kein JS-Framework                     |
| Tests         | pytest + `httpx.AsyncClient` (ASGI-Transport) |

## Konventionen

Diese Regeln sind nicht verhandelbar — sie sind der Grund, warum die Daten
langfristig auswertbar bleiben.

### Geldbeträge

- **Immer `int` in Cent.** Niemals `float`, niemals `Decimal` in der DB-Spalte.
- Spaltentyp ist `BIGINT`. Negativ = Ausgabe, positiv = Einnahme/Erstattung.
- Umrechnung passiert ausschließlich an der API-Grenze (Pydantic-Schema),
  nie irgendwo mitten in der Businesslogik.
- `line_items.qty` ist die einzige Ausnahme: `NUMERIC(10,3)`, weil Mengen
  echte Bruchteile haben (0,375 kg). Preise dort sind wieder Cent-Integer.
- Rundung: `round_half_up`, kaufmännisch. Pythons eingebautes `round()` macht
  Banker's Rounding und ist hier **falsch** — siehe `app/money.py`.

### Zeit

- Alle Zeitstempel sind `TIMESTAMPTZ`, timezone-aware, in **UTC** gespeichert.
- Naive Datetimes werden an der API-Grenze als UTC interpretiert und sofort
  konvertiert (`app/schemas/common.py:as_utc`), nie blind durchgereicht. Ein
  naives Datum in der DB sähe korrekt aus und wäre je nach Serverzeitzone um
  Stunden daneben — der teuerste Fehler in diesem Datenmodell.
- `datetime.now(timezone.utc)`, nie `datetime.utcnow()` (das ist naiv).
- Anzeige/Formatierung ist Sache des Templates, nicht der Datenschicht.

### `source` / `external_id`

Jede Buchung trägt eine Herkunft. Das ist das Muster, an dem später
Bankanbindung, PayPal etc. andocken, ohne das Schema zu ändern.

- `source` ist ein freies Textfeld, aber praktisch eine Enum:
  `manual` (Handeingabe / API), später z. B. `dkb`, `paypal`, `receipt`.
- `external_id` ist die ID **im Quellsystem**. Bei `manual` wird dort der
  `Idempotency-Key` abgelegt.
- `UNIQUE (source, external_id)` ist die Deduplizierungs-Klammer. `NULL` in
  `external_id` ist erlaubt und kollidiert in Postgres nicht mit sich selbst —
  Buchungen ohne Idempotency-Key sind also beliebig oft anlegbar.
- Neue Quellen **nie** über eine neue Tabelle, immer über einen neuen
  `source`-Wert.

### IDs

- UUIDv7 wo möglich (zeitsortiert → bessere Index-Lokalität), sonst uuid4.
- `uuid.uuid7()` gibt es erst ab CPython 3.14; bis dahin greift die eigene
  Implementierung in `app/db/uuid7.py` (RFC 9562).

### Sonstiges

- Kein Business-Code in Routern. Router validieren und delegieren an
  `app/services/`.
- Statuswerte als Textspalten, nicht als Postgres-Enum — Migrationen auf
  Enums sind unangenehm, und die Werte ändern sich hier noch.

## Datenmodell

```
transactions ──1:n──> line_items
     ^
     └──0:n──── attachments   (transaction_id ist NULLABLE:
                               ein Beleg kann vor der Buchung da sein)
```

`attachments.file_path` wird durch die Retention auf `NULL` gesetzt, sobald das
Bild von der Platte fliegt; `file_deleted_at` hält fest, wann. `ocr_raw`,
`sha256` und alle `line_items` bleiben **dauerhaft** erhalten — die Bilddatei
ist wegwerfbar, das Extraktionsergebnis nicht.

## Beleg-Retention

Nur die `RECEIPT_KEEP_COUNT` (Default 10) neuesten Belegbilder bleiben auf der
Platte. Der Cleanup läuft als BackgroundTask nach jedem Upload.

- Löschbar sind **ausschließlich** Attachments mit `ocr_status = 'done'`.
- `pending` und `needs_review` werden **nie** gelöscht, egal wie alt.
- Gelöscht wird die Datei; die DB-Zeile bleibt, `file_path = NULL`,
  `file_deleted_at = now()`.

Die Liste der löschbaren Status steht als `DELETABLE_OCR_STATUSES` in
`app/services/retention.py`. Wer echtes OCR einhängt, das andere Endzustände
produziert, erweitert dort.

## Auth

Ein statischer Bearer-Token aus `API_TOKEN`, geprüft per Dependency auf allen
`/api`-Routen. Vergleich mit `secrets.compare_digest` (timing-safe).
`/` und `/health` sind offen. Kein OAuth, keine User-Tabelle — die App steht
hinter Tailscale, das ist die eigentliche Zugriffskontrolle.

## Befehle

Alles läuft über Docker Compose. Der LXC-Host braucht kein Python.

```bash
# Dev (override.yml wird automatisch gemerged, Reload aktiv, Port 127.0.0.1:8000)
docker compose up -d
docker compose logs -f api

# Migrationen
docker compose exec api alembic upgrade head
docker compose exec api alembic revision --autogenerate -m "beschreibung"
docker compose exec api alembic downgrade -1

# Tests (eigene Test-DB im selben Postgres-Container)
docker compose exec api pytest
docker compose exec api pytest -k idempotency -v

# Shell / DB
docker compose exec api bash
docker compose exec db psql -U finance -d finance

# Prod
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
./scripts/deploy.sh
./scripts/backup.sh
```

Lokal ohne Docker (nur wenn `uv` installiert ist — auf diesem Host ist es das
nicht, und System-Python ist 3.11):

```bash
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
uv run pytest
```

## Umgebungsvariablen

Siehe `.env.example`. Kurzfassung:

| Variable             | Bedeutung                                        |
| -------------------- | ------------------------------------------------ |
| `DATABASE_URL`       | `postgresql+asyncpg://…` — Treiber muss `asyncpg` sein |
| `API_TOKEN`          | Bearer-Token für `/api/*`                        |
| `DATA_DIR`           | Wurzel für Belege, Default `/data`               |
| `LOG_LEVEL`          | `DEBUG` … `CRITICAL`                             |
| `RECEIPT_KEEP_COUNT` | Wie viele Belegbilder auf der Platte bleiben     |

`.env` ist in `.gitignore` und gehört dort auch hin.

## Bewusst nicht gebaut

Bankanbindung, PayPal, Splitwise, echtes OCR, Kategorien-Verwaltung, Budgets,
Multi-User, Reverse Proxy. Die Struktur ist dafür offen gehalten
(`source`-Muster, OCR-Protocol, nullable `transaction_id`), aber nichts davon
wird jetzt implementiert. Nicht vorauseilend anfangen.
