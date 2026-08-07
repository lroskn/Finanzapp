# Finanz-App

Selbstgehostete Ausgabenerfassung. FastAPI + Postgres, läuft in einem
Debian-LXC auf Proxmox, erreichbar über Tailscale.

Erfasst manuelle Buchungen und nimmt Belegbilder entgegen. Die OCR-Verarbeitung
ist als Schnittstelle vorbereitet, aber bewusst nicht implementiert — siehe
[Belege und OCR](#belege-und-ocr).

Konventionen und Architekturentscheidungen stehen in [CLAUDE.md](CLAUDE.md).

---

## Inhalt

- [Schnellstart](#schnellstart)
- [Konfiguration](#konfiguration)
- [API](#api)
- [Weboberfläche](#weboberfläche)
- [Belege und OCR](#belege-und-ocr)
- [Beleg-Retention](#beleg-retention)
- [Betrieb](#betrieb)
- [Tests](#tests)
- [Nicht enthalten](#nicht-enthalten)

---

## Schnellstart

Voraussetzung ist Docker mit Compose-Plugin. Python wird auf dem Host nicht
gebraucht.

```bash
git clone <repo> /opt/finance
cd /opt/finance

cp .env.example .env
$EDITOR .env            # mindestens POSTGRES_PASSWORD, API_TOKEN, DATABASE_URL

openssl rand -hex 32    # taugt als API_TOKEN

docker compose up -d --build
docker compose exec api alembic upgrade head
```

Danach:

```bash
curl -s http://127.0.0.1:8000/health
# {"status":"ok","database":"ok"}
```

Die Übersicht liegt auf <http://127.0.0.1:8000/>, die interaktive
API-Dokumentation auf <http://127.0.0.1:8000/docs>.

> **Bind-Mount und Dateirechte.** Der Dev-Container läuft als uid 1000, das
> Arbeitsverzeichnis wird nach `/app` gemountet. Damit `alembic revision
> --autogenerate` in `migrations/versions/` schreiben kann, muss das
> Verzeichnis dieser uid gehören:
> ```bash
> chown -R 1000:1000 /opt/finance
> ```
> Für den normalen Betrieb und für `pytest` ist das nicht nötig.

---

## Konfiguration

Alles über Umgebungsvariablen, dokumentiert in
[`.env.example`](.env.example). `.env` ist in `.gitignore`.

| Variable             | Pflicht | Default             | Bedeutung                                   |
| -------------------- | ------- | ------------------- | ------------------------------------------- |
| `DATABASE_URL`       | ja      | —                   | DSN, Treiber **muss** `+asyncpg` sein       |
| `POSTGRES_USER`      | ja      | `finance`           | muss zu `DATABASE_URL` passen               |
| `POSTGRES_PASSWORD`  | ja      | —                   | dito                                        |
| `POSTGRES_DB`        | ja      | `finance`           | dito                                        |
| `API_TOKEN`          | ja      | —                   | Bearer-Token für `/api/*`                   |
| `DATA_DIR`           | nein    | `/data`             | Belege unter `$DATA_DIR/receipts/`          |
| `LOG_LEVEL`          | nein    | `INFO`              | `DEBUG` … `CRITICAL`                        |
| `RECEIPT_KEEP_COUNT` | nein    | `10`                | Belegbilder, die auf der Platte bleiben     |

Ein falscher Treiber in `DATABASE_URL` oder ein ungültiges `LOG_LEVEL` bricht
den Start sofort ab, statt später im ersten Request aufzufallen.

---

## API

Alle Routen unter `/api` brauchen den Bearer-Token. `/` und `/health` sind
offen.

Für die Beispiele:

```bash
export TOKEN="dein-api-token"
export BASE="http://127.0.0.1:8000"
```

### `GET /health`

DB-Ping. Liefert `503`, wenn die Datenbank nicht erreichbar ist — der
Prod-Healthcheck hängt daran.

```bash
curl -s $BASE/health
```

```json
{ "status": "ok", "database": "ok" }
```

### `GET /`

HTML-Liste der letzten 50 Buchungen, nach Buchungsdatum absteigend.

```bash
curl -s $BASE/
```

### `GET /neu`

Formular für Buchung und Belegupload — siehe [Weboberfläche](#weboberfläche).

### `POST /api/expenses`

Legt eine Buchung an. **`amount_cents` ist ein Integer in Cent, negativ für
Ausgaben.** Ein Float wird mit `422` abgelehnt.

```bash
curl -s -X POST $BASE/api/expenses \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
        "merchant": "Rewe",
        "amount_cents": -1999,
        "payment_method": "girocard",
        "category": "Lebensmittel",
        "note": "Wocheneinkauf"
      }'
```

`201 Created`:

```json
{
  "id": "019fcca1-79b4-7912-b217-eb4827586832",
  "booked_at": "2026-08-04T11:56:02.354443Z",
  "merchant": "Rewe",
  "amount_cents": -1999,
  "currency": "EUR",
  "category": "Lebensmittel",
  "payment_method": "girocard",
  "note": "Wocheneinkauf",
  "source": "manual",
  "external_id": null,
  "status": "confirmed",
  "created_at": "2026-08-04T11:56:02.356366Z",
  "updated_at": "2026-08-04T11:56:02.356368Z",
  "line_items": []
}
```

Felder: `merchant`, `amount_cents` und `payment_method` sind Pflicht.
`booked_at` ist optional und wird sonst auf jetzt (UTC) gesetzt; ein Wert mit
Zeitzone wird nach UTC konvertiert, ein Wert ohne Zeitzone als UTC gelesen.

**Mit Positionen.** Fehlt `total_cents`, wird es aus `qty × unit_price_cents`
kaufmännisch gerundet berechnet (0,375 × 599 = 224,625 → **225**):

```bash
curl -s -X POST $BASE/api/expenses \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
        "merchant": "Rewe",
        "amount_cents": -483,
        "payment_method": "girocard",
        "line_items": [
          {"name": "Milch",  "qty": "2",     "unit_price_cents": 129, "total_cents": 258},
          {"name": "Äpfel",  "qty": "0.375", "unit_price_cents": 599}
        ]
      }'
```

**Idempotent wiederholen.** Mit dem Header `Idempotency-Key` wird der Wert als
`external_id` unter `source='manual'` abgelegt. Ein zweiter Aufruf mit
demselben Key legt nichts Neues an, sondern gibt die bestehende Buchung mit
`200` statt `201` zurück:

```bash
curl -s -o /dev/null -w '%{http_code}\n' -X POST $BASE/api/expenses \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: bon-2026-08-04-001" \
  -d '{"merchant":"Rewe","amount_cents":-1999,"payment_method":"girocard"}'
# 201

curl -s -o /dev/null -w '%{http_code}\n' -X POST $BASE/api/expenses \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: bon-2026-08-04-001" \
  -d '{"merchant":"Rewe","amount_cents":-1999,"payment_method":"girocard"}'
# 200
```

Entscheidend ist allein der Key, nicht der Rumpf: ein Retry mit leicht
abweichendem Inhalt gibt die **ursprüngliche** Buchung zurück. Ohne Key sind
identische Buchungen beliebig oft anlegbar — `external_id` bleibt dann `NULL`,
und `NULL` kollidiert in Postgres nicht mit sich selbst.

### `GET /api/expenses`

Gefiltert und paginiert, neueste zuerst.

| Query    | Default | Bedeutung                          |
| -------- | ------- | ---------------------------------- |
| `status` | —       | exakter Vergleich                  |
| `source` | —       | exakter Vergleich, z. B. `manual`  |
| `from`   | —       | `booked_at >=`, **inklusiv**       |
| `to`     | —       | `booked_at <=`, **inklusiv**       |
| `limit`  | `50`    | 1–200                              |
| `offset` | `0`     | ≥ 0                                |

```bash
curl -s -G $BASE/api/expenses \
  -H "Authorization: Bearer $TOKEN" \
  --data-urlencode "from=2026-08-01T00:00:00+00:00" \
  --data-urlencode "to=2026-08-31T23:59:59+00:00" \
  --data-urlencode "status=confirmed" \
  --data-urlencode "limit=20" \
  --data-urlencode "offset=0"
```

```json
{ "items": [ … ], "total": 137, "limit": 20, "offset": 0 }
```

`total` ist die Gesamtzahl der Treffer **ohne** `limit`/`offset`. Sortiert wird
nach `(booked_at DESC, id DESC)` — der zweite Schlüssel sorgt dafür, dass bei
gleichem Zeitstempel keine Zeile zwischen zwei Seiten verschwindet.

### `POST /api/receipts`

`multipart/form-data`, Feld `file`, ein oder mehrere Bilder. Antwortet
**sofort** mit `202`; OCR und Retention laufen danach im Hintergrund.

```bash
curl -s -X POST $BASE/api/receipts \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@bon.jpg;type=image/jpeg"
```

```json
{
  "attachments": [
    {
      "id": "019fcca1-d475-7ffe-b0e0-8430557e5b2a",
      "transaction_id": null,
      "file_path": "/data/receipts/2026/08/22b8948f….png",
      "file_deleted_at": null,
      "sha256": "22b8948f844f37413d310c0f7a56b018a2cd9c2bb740d1cc9f118e3e3d543e28",
      "mime_type": "image/png",
      "ocr_status": "pending",
      "ocr_model": null,
      "created_at": "2026-08-04T11:56:25.589304Z",
      "duplicate": false
    }
  ]
}
```

Mehrere Dateien in einem Aufruf:

```bash
curl -s -X POST $BASE/api/receipts \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@bon1.jpg;type=image/jpeg" \
  -F "file=@bon2.jpg;type=image/jpeg" \
  -F "file=@bon3.png;type=image/png"
```

**Duplikate.** Der sha256 des Inhalts entscheidet, nicht der Dateiname.
Ist der Hash bereits bekannt, wird weder eine Datei geschrieben noch eine Zeile
angelegt — der vorhandene Datensatz kommt mit `"duplicate": true` zurück.

Abgelegt wird nach `$DATA_DIR/receipts/YYYY/MM/<sha256>.<ext>`. Weil der Hash
der Dateiname ist, kann ein Doppelupload nichts überschreiben, was nicht
ohnehin byte-gleich wäre.

### Auth

```bash
curl -s -o /dev/null -w '%{http_code}\n' $BASE/api/expenses
# 401

curl -s -o /dev/null -w '%{http_code}\n' $BASE/api/expenses \
  -H "Authorization: Bearer falsch"
# 401
```

Der Vergleich läuft über `secrets.compare_digest`, damit die Antwortzeit nicht
verrät, wie viele Zeichen gestimmt haben. Ein leeres `API_TOKEN` liefert `500` —
eine Fehlkonfiguration ist kein Auth-Problem und soll nicht als `401` getarnt
stundenlang gesucht werden.

---

## Weboberfläche

Zwei Seiten, beide ohne Token erreichbar:

| Seite  | Zweck                                            |
| ------ | ------------------------------------------------ |
| `/`    | Die letzten 50 Buchungen, read-only              |
| `/neu` | Buchung anlegen und Belegbilder hochladen        |

`/neu` ist ein **Client der eigenen API**, kein zweiter Schreibweg. Die Seite
liefert nur das Formular; abgeschickt wird per `fetch` gegen `/api/expenses`
bzw. `/api/receipts` mit `Authorization: Bearer …`.

Beim ersten Aufruf fragt die Seite nach dem Token und legt ihn im
`localStorage` des Browsers ab. Ein `401` löscht ihn wieder und blendet das
Feld erneut ein. Der Server kennt den `localStorage` nicht und liefert den
Token nie im HTML aus — die offene Seite allein kann also nichts schreiben.

Details, die im Formular stecken:

- **Euro rein, Cent raus.** Die Eingabe wird per String-Arithmetik in einen
  Cent-Integer umgerechnet, kaufmännisch gerundet — ohne `float`, damit
  dieselbe Ungenauigkeit gar nicht erst entsteht, die `app/money.py`
  serverseitig vermeidet. Ausgabe/Einnahme setzt das Vorzeichen.
- **Idempotency-Key pro Formular.** Wird beim Absenden erzeugt und erst nach
  Erfolg erneuert. Ein Doppeltipp oder ein Retry nach abgerissener
  Mobilfunkverbindung legt damit keine zweite Buchung an; die Antwort ist
  dann `200` statt `201` und die Seite meldet „war schon angelegt".
- **Zeitpunkt ist Ortszeit.** Das `datetime-local`-Feld hat keine Zone; die
  Seite rechnet vor dem Absenden nach UTC um, statt einen naiven Wert zu
  schicken, den die API als UTC lesen würde.
- **`crypto.randomUUID()` wird nicht benutzt** — die gibt es nur im Secure
  Context, und die App läuft über `http://` im Tailnet. Die UUID entsteht aus
  `crypto.getRandomValues`.

### Auf dem iPhone

`/neu` in Safari öffnen, Teilen → „Zum Home-Bildschirm". Die Seite ist
mobil-first: die Eingabefelder stehen auf 16 px, damit iOS beim Fokus nicht
hineinzoomt, und der Datei-Dialog kommt ohne `capture`-Attribut, sodass Kamera,
Fotomediathek und Dateien zur Auswahl stehen.

> Die Kamera liefert standardmäßig **HEIC**. Der Upload nimmt das an —
> es gibt keine MIME-Prüfung —, für späteres OCR ist JPEG die bessere Wahl:
> *Einstellungen → Kamera → Formate → Maximale Kompatibilität*.

Kurzbefehle bleiben parallel möglich und sind für „Beleg aus dem Teilen-Sheet"
weiterhin der bequemere Weg: `POST` auf `/api/receipts`, Anfragetext **Formular**,
Feld `file` vom Typ **Datei**.

## Belege und OCR

Es gibt **kein** echtes OCR. `app/ocr/base.py` enthält nur den Vertrag
(`OCREngine`-Protocol) und eine `NoopOCR`, die den Status auf `skipped` setzt.

Die Verarbeitung läuft über FastAPI-`BackgroundTasks`. Die Funktionen in
`app/ocr/tasks.py` nehmen ausschließlich IDs entgegen und öffnen ihre eigene
Session — sie sind damit unverändert von einem echten Worker aufrufbar, sobald
einer existiert. Eine neue Engine wird in `get_ocr_engine()` eingehängt, die
Aufrufer bleiben unangetastet.

Statuswerte: `pending` → `done` | `skipped` | `needs_review` | `failed`.

---

## Beleg-Retention

Nur die neuesten `RECEIPT_KEEP_COUNT` Belegbilder bleiben auf der Platte. Der
Cleanup läuft nach jedem Upload im Hintergrund.

1. Das Schonfenster umfasst die neuesten `RECEIPT_KEEP_COUNT` Attachments, die
   noch eine Datei haben — **unabhängig vom Status**.
2. Von den älteren wird nur gelöscht, was `ocr_status = 'done'` hat.
3. `pending` und `needs_review` werden **nie** gelöscht, egal wie alt.

Gelöscht wird ausschließlich die Datei. Die DB-Zeile bleibt bestehen,
`file_path` wird `NULL`, `file_deleted_at` wird gesetzt. **`ocr_raw`, `sha256`
und die zugehörigen `line_items` bleiben dauerhaft erhalten** — das Bild ist
wegwerfbar, das Extraktionsergebnis nicht.

> **Mit der ausgelieferten `NoopOCR` räumt der Cleanup nichts ab.** Sie setzt
> `skipped`, und `skipped` ist nicht löschbar — aus einem übersprungenen Beleg
> wurde ja noch nichts gewonnen. Erst wenn eine echte Engine `done` setzt,
> greift die Retention. Die Menge der löschbaren Status steht als
> `DELETABLE_OCR_STATUSES` in `app/services/retention.py`.

Weil geschützte Belege das Schonfenster mitbelegen, können zeitweise mehr als
`RECEIPT_KEEP_COUNT` Dateien auf der Platte liegen. Das ist gewollt: ein nicht
verarbeiteter Beleg darf nicht verschwinden, nur weil neuere dazukamen.

---

## Betrieb

### Dev

`docker-compose.override.yml` wird von `docker compose` automatisch
dazugemischt: Code als Bind-Mount, `uvicorn --reload`, Postgres auf
`127.0.0.1:5432`.

Die Bind-Adresse des API-Ports steuert `BIND_ADDR` (Default `127.0.0.1`):

```bash
BIND_ADDR=0.0.0.0    # in .env — macht den Port im LAN erreichbar
docker compose up -d
```

Das ist der Weg, wenn Tailscale nicht im LXC selbst, sondern als
Subnet-Router auf Proxmox-Ebene läuft: das Tailnet erreicht den LXC dann über
seine LAN-IP, und dafür muss der Port an `0.0.0.0` hängen.

> **`/` und `/health` brauchen keinen Token.** Mit `BIND_ADDR=0.0.0.0` kann
> jeder im LAN die vollständige Buchungsliste lesen — nicht nur das Tailnet.
> Wer das nicht will, beschränkt den Port per Firewall auf das
> Subnet-Router-Interface oder legt die Startseite hinter den Token.
> Der Postgres-Port bleibt in jedem Fall auf `127.0.0.1`.

```bash
docker compose up -d
docker compose logs -f api
docker compose exec api bash
docker compose exec db psql -U finance -d finance
```

### Prod

Die Overlay-Datei wird durch die expliziten `-f` **nicht** geladen — kein
Reload, kein Bind-Mount, kein DB-Port nach außen. Der API-Port ist an `0.0.0.0`
gebunden, weil der Zugriff über Tailscale läuft.

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```

> Auf dem LXC gehört davor eine Firewall, die 8000 nur auf `tailscale0`
> zulässt. Ein Reverse Proxy ist bewusst nicht Teil dieses Setups.

### Deployment

```bash
./scripts/deploy.sh
```

`git pull --ff-only` → Image bauen → DB starten → `alembic upgrade head` →
App starten → auf `/health` warten. Antwortet der Health-Check nicht, endet das
Skript mit Exit-Code ≠ 0 und zeigt die letzten Logzeilen. Mehrfaches Ausführen
ist harmlos.

### Backup

```bash
./scripts/backup.sh
```

Schreibt nach `$BACKUP_DIR` (Default `/backup`):

- `finance-db-<YYYYmmdd-HHMMSS>.sql.gz` — `pg_dump --clean --if-exists`, gzip
- `finance-receipts-<YYYYmmdd-HHMMSS>.tar.gz` — die Dateien aus `/data/receipts`

Beide werden zuerst als `.part` geschrieben und erst am Ende umbenannt: ein
abgebrochener Lauf soll keine halbe Datei hinterlassen, die wie ein gültiges
Backup aussieht. Retention: `RETENTION_DAYS`, Default 14 Tage.

Für cron:

```cron
17 3 * * *  /opt/finance/scripts/backup.sh >> /var/log/finance-backup.log 2>&1
```

Restore:

```bash
gunzip -c /backup/finance-db-20260804-031700.sql.gz \
  | docker compose exec -T db psql -U finance -d finance
```

### Migrationen

```bash
docker compose exec api alembic upgrade head
docker compose exec api alembic revision --autogenerate -m "beschreibung"
docker compose exec api alembic downgrade -1
```

Die DB-URL kommt immer aus `DATABASE_URL`, nie aus `alembic.ini` — eine Quelle
der Wahrheit, und keine Credentials im Repo.

---

## Tests

```bash
docker compose exec api pytest
docker compose exec api pytest -k idempotenz -v
```

Die Tests laufen gegen eine echte Postgres-Datenbank (`<db>_test`, wird bei
jedem Lauf neu angelegt), nicht gegen SQLite: JSONB, `TIMESTAMPTZ` und das
Verhalten von `NULL` in Unique-Constraints sind genau die Eigenschaften, auf
denen dieses Datenmodell aufbaut. Das Schema entsteht per `alembic upgrade
head`, damit die Migration bei jedem Lauf mitgeprüft wird.

Abgedeckt: Idempotenz von `POST /api/expenses`, sha256-Duplikaterkennung beim
Upload, Auth (401 ohne und mit falschem Token), kaufmännische Cent-Rundung,
Paginierung samt stabiler Sortierung, und die Retention-Regeln inklusive der
Zusicherung, dass geschützte Status nicht löschbar sind.

Mit `TEST_DATABASE_URL` lässt sich eine abweichende Test-DB setzen.

---

## Nicht enthalten

Bankanbindung, PayPal, Splitwise, echtes OCR, Kategorien-Verwaltung, Budgets,
Multi-User, Reverse Proxy.

Die Struktur ist dafür offen: neue Importquellen bekommen einen neuen
`source`-Wert statt einer neuen Tabelle, OCR hängt sich an `get_ocr_engine()`,
und `attachments.transaction_id` ist bewusst `NULL`-bar, damit ein Beleg vor
seiner Buchung existieren kann.
