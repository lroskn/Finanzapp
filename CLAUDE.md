# CLAUDE.md — Finanz-App

Selbstgehostete Finanz-/Ausgaben-App. Läuft in einem Debian-LXC auf Proxmox,
Zugriff ausschließlich über Tailscale. Kein öffentlicher Reverse Proxy.

## Überblick

Eine FastAPI-Anwendung mit Postgres-Backend, die manuelle Ausgaben erfasst und
Belegbilder entgegennimmt. Die OCR-Verarbeitung läuft als **eigener Container**
(`ocr/`) und wird über `OCR_URL` angesprochen; die App selbst enthält keine
Bildverarbeitung. Ist `OCR_URL` leer, greift `NoopOCR` und Uploads landen auf
`skipped` — die Anwendung läuft dann vollständig ohne den Dienst weiter.

## Maschine

Die Anwendung läuft nur hier. Wer Größen abschätzt — Laufzeiten, RAM, Platte —
misst gegen diese Zahlen, nicht gegen einen Entwicklerlaptop.

| | |
| --------------- | -------------------------------------------------------- |
| Host            | Proxmox VE, Intel Core i3-9100 @ 3,60 GHz, 16 GB RAM      |
| CPU-Kerne       | 4 physisch, **kein SMT** — 4 Threads insgesamt            |
| Befehlssätze    | `sse4_2`, `avx`, `avx2`, `fma`; **kein AVX-512**          |
| GPU             | **keine** — jedes ML-Paket muss aus dem CPU-Index kommen  |
| LXC             | VMID 204, `finance-tracker`, Debian 12 (bookworm)         |
| LXC-RAM         | 5120 MB + 2048 MB Swap                                    |
| LXC-Kerne       | 4, ungedrosselt (`cpu.max = max`)                         |
| LXC-Platte      | **16 GB** — der eigentliche Engpass                       |
| Kernel          | vom Host geteilt (LXC hat keinen eigenen)                 |
| Docker          | 29.7.1, Compose v5.4.0, `overlayfs` über containerd       |
| System-Python   | 3.11.2 — die App braucht 3.12 und läuft nur im Container  |

Drei Konsequenzen, die immer wieder zubeißen:

- **Die Platte, nicht das RAM, ist knapp.** Das OCR-Image allein wiegt 2,5 GB.
  Der stille Fresser ist der Docker-**Build-Cache**: er wuchs schon einmal auf
  mehrere GB, während `docker images` harmlos aussah, und beendete einen
  Messlauf mit `no space left on device`. `docker system df` zeigt ihn,
  `docker builder prune -af` räumt ihn weg.
- **Der containerd-Snapshotter meldet Image-Größen falsch.**
  `docker image inspect --format '{{.Size}}'` zeigte 613 MB, wo real 2,62 GB
  lagen. `docker images` bzw. `docker system df` sind die ehrlichen Quellen.
- **Vier Kerne teilen sich alles** — Postgres, API und OCR. Ein Belegbild
  braucht darauf rund 2,3 s.

Werte per `pct set <VMID> --memory … --swap … --cores …` änderbar; das greift
bei LXC sofort, ohne Neustart.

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
  `manual` (Handeingabe / API), `receipt` (auf der Prüfseite aus einem
  Belegbild gebucht), später z. B. `dkb`, `paypal`.
- `external_id` ist die ID **im Quellsystem**. Bei `manual` wird dort der
  `Idempotency-Key` abgelegt, bei `receipt` der `sha256` des Belegbildes.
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

product_aliases              (bewusst ohne Beziehung zu line_items —
                              Nachschlagewerk, keine Buchungsdaten)
```

`attachments.file_path` wird durch die Retention auf `NULL` gesetzt, sobald das
Bild von der Platte fliegt; `file_deleted_at` hält fest, wann. `ocr_raw`,
`sha256` und alle `line_items` bleiben **dauerhaft** erhalten — die Bilddatei
ist wegwerfbar, das Extraktionsergebnis nicht.

## Wörterbuch

`product_aliases` beantwortet genau eine Frage: was ist `BADEJUNGE SCH.`
eigentlich? Antwort ist eine Kategorie (`Käse`), kein Produktname — der Beleg
zeigt weiterhin den Rohtext, so wie er gedruckt wurde.

Es wird von Hand gefüllt und wächst mit jedem geprüften Beleg. Das ist der
Grund, warum kein Vision-Modell pro Beleg läuft: ein Haushalt kauft im Kreis,
das Wörterbuch sättigt nach 20–30 Belegen.

### Normalisiert schreiben, roh anzeigen

`raw_name` steht **immer** normalisiert in der DB. Normalisiert wird
ausschließlich in `app/services/aliases.py:normalize()`:

```
NFKC → Großbuchstaben → Umlaute falten (Ä→AE, Ö→OE, Ü→UE, ß→SS)
     → Whitespace-Ketten zu einem Leerzeichen → Satzzeichen an den Rändern weg
```

Umlaute werden gefaltet, weil Thermodrucker inkonsistent sind — derselbe
Artikel erscheint als `MÜSLI` und als `MUESLI`. NFKC muss **vor** dem Falten
laufen: bei zerlegten Umlauten (`U` + Kombinationszeichen) sähe die
Fold-Tabelle sonst nur ein blankes U und lieferte `MUSLI`.

Wer an einer zweiten Stelle normalisiert, produziert Einträge, die nie wieder
getroffen werden und in der Tabelle trotzdem korrekt aussehen.

### Eindeutigkeit

`merchant IS NULL` heißt „gilt bei allen Händlern"; ein Wert wird nur gesetzt,
wenn dieselbe Abkürzung bei zwei Händlern Verschiedenes bedeutet. Der Lookup
nimmt den händlerspezifischen Eintrag, sonst den globalen.

Deshalb **zwei partielle Unique-Indizes** statt eines `UNIQUE (merchant,
raw_name)`: NULL kollidiert in Postgres nicht mit sich selbst — dieselbe
Eigenschaft, die bei `transactions.external_id` erwünscht ist, würde hier
denselben globalen Eintrag beliebig oft durchlassen.

```sql
UNIQUE (merchant, raw_name) WHERE merchant IS NOT NULL
UNIQUE (raw_name)           WHERE merchant IS NULL
```

`ON CONFLICT` muss bei partiellen Indizes das Prädikat mitnennen, sonst findet
Postgres den Index nicht. Daher die zwei Zweige in `upsert()`.

### Herkunft und Freigabe sind zwei Dinge

- `origin` (`manual` | `llm`) sagt, **woher** der Eintrag kam.
- `confirmed_at` sagt, ob **ein Mensch** ihn abgesegnet hat. `NULL` = Vorschlag.

Ein `upsert(..., confirmed=False)` überschreibt **nie** einen bestätigten
Eintrag — die `DO UPDATE`-Klausel trägt dafür ein `WHERE confirmed_at IS NULL`.
Ohne das würde ein Durchlauf der LLM-Klassifizierung Handarbeit plattmachen,
und zwar unbemerkt.

`category` ist `NOT NULL`: im Wörterbuch stehen nur Einträge, die etwas
behaupten. „Gesehen, aber unklassifiziert" ergibt sich aus den Belegpositionen
ohne Treffer, nicht aus NULL-Zeilen hier — sonst verstopfen OCR-Verleser die
Tabelle.

### Unscharfer Lookup

Ein verlesenes Zeichen (`BADEJUNCE SCH`) verfehlt den exakten Treffer und
würde beim Speichern einen **zweiten** Eintrag für dasselbe Produkt anlegen —
so nistet sich OCR-Müll dauerhaft im Wörterbuch ein. `pg_trgm` fängt das über
Trigram-Ähnlichkeit ab (Migration 0003, nur die Extension, kein Index —
begründet dort).

- **Ein unscharfer Treffer ist ein Vorschlag, keine Auflösung.** Exakt setzt
  die Kategorie, unscharf landet auf der Prüfseite und wartet auf einen Klick.
  Eine falsche unscharfe Zuordnung kategorisiert *still* falsch; einen
  Nicht-Treffer sieht man sofort.
- Schwelle `SIMILARITY_THRESHOLD = 0.45`, nicht der pg_trgm-Default von 0.30 —
  der ist für Artikelnamen zu locker. Nebeneffekt: Namen mit drei Zeichen
  (`TOM`) matchen gar nicht mehr unscharf, dort ist jeder Verleser zu riskant.
- Unscharf gesucht wird **nur** für Positionen ohne exakten Treffer
  (`lookup_many()`). Das begrenzt sich selbst: anfangs fehlt vieles, aber das
  Wörterbuch ist klein; später ist es groß, aber es fehlt kaum noch etwas.

### Keine Fremdschlüssel zu `line_items`

Buchungen **kopieren** die Kategorie beim Bestätigen, sie verweisen nicht auf
den Alias. Eine bestätigte Buchung ist ein abgeschlossener Datensatz und darf
sich nicht ändern, weil jemand später ein Wörterbucheintrag korrigiert; einen
Alias zu löschen darf keine Buchung anfassen. Korrekturen nachzuziehen bleibt
möglich — aber als bewusste Aktion, nicht als Nebenwirkung.

## Beleg-Retention

Nur die `RECEIPT_KEEP_COUNT` (Default 10) neuesten Belegbilder bleiben auf der
Platte. Der Cleanup läuft als BackgroundTask nach jedem Upload.

- Löschbar sind **ausschließlich** Attachments mit `ocr_status = 'done'`.
- `pending` und `needs_review` werden **nie** gelöscht, egal wie alt.
- Gelöscht wird die Datei; die DB-Zeile bleibt, `file_path = NULL`,
  `file_deleted_at = now()`.

`done` heißt in dieser App **„von einem Menschen geprüft und gebucht"**, nicht
„OCR ist durchgelaufen". Gesetzt wird der Status ausschließlich in
`app/services/booking.py`, wenn du auf der Prüfseite bestätigst.

Das ist der Grund, warum die Retention ohne zusätzliche Bedingung korrekt
bleibt: die Prüfseite braucht das Bild, und solange niemand geprüft hat, steht
der Beleg nicht auf `done` und wird nicht angefasst. Eine OCR-Engine, die
selbst `done` setzt, bricht diese Kopplung — sie würde Bilder wegräumen, bevor
du sie ansehen konntest. Engines enden deshalb auf `needs_review` oder
`failed`, nie auf `done`.

Die Liste der löschbaren Status steht als `DELETABLE_OCR_STATUSES` in
`app/services/retention.py`.

## OCR

Eigener Compose-Dienst (`ocr/`), erreichbar nur im Compose-Netz — **niemals ein
Port nach außen**: der Dienst hat keine Authentifizierung, und ein Beleg zeigt
Uhrzeit, Filiale und die letzten Kartenziffern.

Der Vertrag ist ein HTTP-Endpunkt, der ein Bild entgegennimmt und Wörter mit
Viereck und Konfidenz zurückgibt (`OCRWord`/`OCRPage` in `app/ocr/base.py`).
Der Zeilenparser wird darauf gebaut und bleibt damit engine-unabhängig — ein
Enginewechsel ist ein Austausch des Containers.

### Engine: docTR, gemessen

Gewählt nach Messung, nicht nach Einschätzung. Das Messgerüst bleibt unter
`tools/ocr-bakeoff/` lauffähig; Maß ist *wie viele Artikelzeilen bekommen sauber
ihren Preis zugeordnet*, nicht Zeichengenauigkeit — Verleser fängt das
Wörterbuch ohnehin ab.

Grundlage: **7 Bons, 50 Artikelzeilen mit Preis.**

| Engine    | Preiszeilen | Drehung richtig | Image   | RAM     |
| --------- | ----------- | --------------- | ------- | ------- |
| **docTR** | **48/50**   | **7/7**         | 2500 MB | 1958 MB |
| PaddleOCR | 42/50       | 4/7             | 2620 MB | 1609 MB |
| RapidOCR  | 41/50       | 2/7             | 965 MB  | 797 MB  |
| Tesseract | 30/50       | 7/7             | 392 MB  | 84 MB   |

Die vollständige Auswertung samt Modellverhalten steht in
`tools/ocr-bakeoff/ERGEBNIS.md`.

**docTR ist auf jedem einzelnen Bon ≥ jeder anderen Engine** — gegen RapidOCR
+7/−0 Zeilen, gegen PaddleOCR +6/−0, gegen Tesseract +18/−0. PaddleOCR ist
strikt dominiert: größer als docTR *und* schlechter.

Die zweite Spalte ist mehr als eine Frage der Bildlage. Bei RapidOCR und
PaddleOCR überlappen die Konfidenzbereiche für richtige und falsche Ausrichtung
vollständig — sie sind sich bei Unsinn genauso sicher wie bei Text. Wer eine
davon nimmt, hat auch später kein Signal dafür, wann ein Beleg schlecht gelesen
wurde. Details in `tools/ocr-bakeoff/ERGEBNIS.md`.

Die trennende Einheit bleibt der Bon, nicht die Zeile: auf Bonebene sind es 3
Siege bei 4 Unentschieden. `tools/ocr-bakeoff/export_groundtruth.py` legt jeden
gebuchten Beleg als Ground Truth ab — nachmessen kostet nur noch einen Befehl.

### Vorverarbeitung

Nur in `ocr/preprocess.py`, dieselbe Ein-Ort-Regel wie bei `normalize()`. Eine
zweite Kopie driftet, und dann misst der Bake-off etwas anderes als der Betrieb.

EXIF → Graustufen → auf 1800 px lange Kante → CLAHE. **Kein** perspektivischer
Warp: die Bons sind zerknittert, nicht schief, und ein Vier-Punkt-Warp
begradigt Perspektive, keine Falten.

`ImageOps.exif_transpose` ist nicht optional. Alle bisherigen Bon-Fotos liegen
im Pixelpuffer quer und tragen `Orientation=6`; `cv2.imread` ignoriert das Tag,
und die Engine bekäme ein um 90° gedrehtes Bild.

### Drehung

Ein Durchlauf bei 0°. Nur wenn die mittlere Konfidenz unter
`OCR_CONF_THRESHOLD` (Default 0.70) liegt, werden die übrigen drei Winkel
probiert — für Bilder ohne EXIF-Tag.

Dass das funktioniert, ist eine Eigenschaft **dieser** Engine: docTR liegt bei
richtiger Ausrichtung auf 0,77–0,83 und bei falscher auf 0,42–0,60. RapidOCR
meldet auf *jeder* Drehung 0,93–0,96, auch bei null Treffern. Wer die Engine
tauscht, muss diese Annahme neu prüfen.

### Status

Eine Engine liefert `needs_review` oder `failed`, **nie** `done`. Das ist keine
Konvention mehr, sondern erzwungen: `OCRResult.__post_init__` wirft. Ein
ausgefallener Dienst endet auf `failed` — die Datei bleibt liegen, der Status
ist wieder aufgreifbar, und die Retention rührt nichts an, was nicht `done` ist.

## Auth

Ein statischer Bearer-Token aus `API_TOKEN`, geprüft per Dependency auf allen
`/api`-Routen. Vergleich mit `secrets.compare_digest` (timing-safe).
`/`, `/health`, `/neu` und `/pruefen` sind offen. Kein OAuth, keine
User-Tabelle — die App steht hinter Tailscale, das ist die eigentliche
Zugriffskontrolle.

Die HTML-Seiten sind **Clients der eigenen API**, kein zweiter Schreibweg.
`/neu` und `/pruefen` liefern nur Markup aus; angelegt wird per `fetch` gegen
`/api/*`, den Token holt sich das JS aus dem `localStorage` des Browsers. Der
Server backt ihn nirgends ins HTML. Wer hier ein serverseitiges Formular-POST
auf eine offene Web-Route ergänzt, macht Schreibzugriffe für jeden auf,
der die Seite erreicht — bei `BIND_ADDR=0.0.0.0` ist das das ganze LAN.

**Auch das Belegbild liegt hinter dem Token** (`/api/receipts/{id}/image`).
Ein Kassenbon zeigt Uhrzeit, Filiale und die letzten Kartenziffern; als offene
Route hinge das am selben LAN. Deshalb holt die Prüfseite das Bild per `fetch`
und hängt es als Blob-URL ins `<img>` — ein `src`-Attribut kann keinen
`Authorization`-Header mitschicken.

## Belege prüfen

`/pruefen` listet Belege ohne Buchung, `/pruefen/{attachment_id}` zeigt Bild
und Positionstabelle. Bestätigen erzeugt über
`POST /api/receipts/{id}/booking` eine Buchung mit `source='receipt'` und
`external_id = attachment.sha256` — der Hash des Bildes ist der natürliche
Idempotenz-Schlüssel, ein zweites Absenden liefert 200 statt einer zweiten
Buchung.

- **Positionen sind freiwillig, aber wenn sie da sind, müssen sie aufgehen.**
  `sum(line_items.total_cents) == transaction.amount_cents`, sonst 422. Ohne
  diese Klammer fällt eine vergessene Zeile erst Monate später in einer
  Auswertung auf. Wer nur Teile einzeln erfassen will, nimmt den Knopf
  „Restbetrag als Position".
- **Auf das Vorzeichen vom Bon ist kein Verlass.** Eine Position ist negativ
  (kostet), eine Gutschrift positiv (Pfandrückgabe, Rabatt, Coupon). Die
  Umsetzung macht die Prüfseite über ein Häkchen pro Zeile.

  Wichtig: das Häkchen ist die **Entscheidung**, nicht bloß eine Erfassungshilfe
  für etwas, das auf dem Papier fehlt. EDEKA, REWE und Lidl drucken alle Beträge
  ohne Vorzeichen, Netto dagegen mit (`Rabatt 30%  -1,05`,
  `EW-Leergut 19%  -0,25`). Wer sich auf das eine oder das andere verlässt,
  liegt bei der Hälfte der Händler falsch.

  Für den Zeilenparser heißt das: ein gedrucktes Minus ist ein *Vorschlag* für
  die Voreinstellung des Häkchens, keine Wahrheit — und ein fehlendes Minus
  bedeutet nichts. Verschluckt der Parser ein gedrucktes Minus, fällt das nicht
  durch, sondern läuft in die 422 der Summenklammer (die Abweichung ist dann
  genau das Doppelte der Gutschrift).
- Der Entwurf liegt im `localStorage`, nicht in der DB. Ein halb ausgefüllter
  Beleg ist keine Buchung und hätte in Listen und Summen nichts verloren.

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

# OCR
docker compose logs -f ocr
docker compose exec ocr python -c \
  "import urllib.request;print(urllib.request.urlopen('http://127.0.0.1:8080/health').read())"

# Engine-Vergleich nachmessen (siehe tools/ocr-bakeoff/README.md)
docker compose exec api python tools/ocr-bakeoff/export_groundtruth.py
cd tools/ocr-bakeoff && ./run.sh doctr && python3 compare.py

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
| `OCR_URL`            | `http://ocr:8080` — leer schaltet auf `NoopOCR`  |
| `OCR_TIMEOUT_S`      | Zeitgrenze pro Aufruf, Default 120               |
| `OCR_CONF_THRESHOLD` | Ab wann der Dienst die Drehung anzweifelt (0.70) |

`.env` ist in `.gitignore` und gehört dort auch hin.

## Bewusst nicht gebaut

Bankanbindung, PayPal, Splitwise, Kategorien-Verwaltung, Budgets,
Multi-User, Reverse Proxy. Die Struktur ist dafür offen gehalten
(`source`-Muster, OCR-Protocol, nullable `transaction_id`), aber nichts davon
wird jetzt implementiert. Nicht vorauseilend anfangen.
