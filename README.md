# Finanz-App

Selbstgehostete Ausgabenerfassung. FastAPI + Postgres, läuft in einem
Debian-LXC auf Proxmox, erreichbar über Tailscale.

Erfasst manuelle Buchungen und nimmt Belegbilder entgegen. Ein Beleg läuft
durch vier Stationen: **OCR** (eigener Container mit docTR) → **Zeilenparser**
(Wörter zu Positionen) → **Wörterbuch** (Bon-Abkürzung zu Warengruppe, optional
per Sprachmodell vorgeschlagen) → **Prüfseite**, wo ein Mensch bestätigt und
bucht.

Jede dieser Stationen ist abschaltbar: ohne `OCR_URL` landen Uploads auf
`skipped`, ohne `ANTHROPIC_API_KEY` fällt die Klassifizierung weg. Die App läuft
in beiden Fällen vollständig weiter, man tippt nur mehr.

Konventionen und Architekturentscheidungen stehen in [CLAUDE.md](CLAUDE.md).

---

## Inhalt

- [Schnellstart](#schnellstart)
- [Konfiguration](#konfiguration)
- [API](#api)
- [Weboberfläche](#weboberfläche)
- [Belege und OCR](#belege-und-ocr)
- [Zeilenparser](#zeilenparser)
- [Wörterbuch](#wörterbuch)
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

| Variable              | Pflicht | Default             | Bedeutung                                  |
| --------------------- | ------- | ------------------- | ------------------------------------------ |
| `DATABASE_URL`        | ja      | —                   | DSN, Treiber **muss** `+asyncpg` sein      |
| `POSTGRES_USER`       | ja      | `finance`           | muss zu `DATABASE_URL` passen              |
| `POSTGRES_PASSWORD`   | ja      | —                   | dito                                       |
| `POSTGRES_DB`         | ja      | `finance`           | dito                                       |
| `API_TOKEN`           | ja      | —                   | Bearer-Token für `/api/*`                  |
| `DATA_DIR`            | nein    | `/data`             | Belege unter `$DATA_DIR/receipts/`         |
| `LOG_LEVEL`           | nein    | `INFO`              | `DEBUG` … `CRITICAL`                       |
| `RECEIPT_KEEP_COUNT`  | nein    | `10`                | Belegbilder, die auf der Platte bleiben    |
| `BIND_ADDR`           | nein    | `127.0.0.1`         | Bind-Adresse des Dev-Ports, siehe [Dev](#dev) |
| `OCR_URL`             | nein    | — (leer)            | z. B. `http://ocr:8080`; leer = `NoopOCR`  |
| `OCR_TIMEOUT_S`       | nein    | `120`               | Zeitgrenze pro OCR-Aufruf                  |
| `OCR_CONF_THRESHOLD`  | nein    | `0.70`              | ab wann der OCR-Dienst die Drehung anzweifelt (im `ocr`-Container gelesen) |
| `ANTHROPIC_API_KEY`   | nein    | — (leer)            | leer = Klassifizierung aus, Endpunkt `503` |
| `CLASSIFY_MODEL`      | nein    | `claude-haiku-4-5`  | Modell für die Wörterbuch-Vorschläge       |
| `CLASSIFY_BATCH_SIZE` | nein    | `50`                | Bezeichnungen pro API-Aufruf               |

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

HTML-Liste der letzten 50 Buchungen, nach Buchungsdatum absteigend, mit
Kategorie. Zeilen mit Positionen öffnen ein Detail-Fenster — siehe
[Weboberfläche](#weboberfläche).

```bash
curl -s $BASE/
```

### `GET /auswertung`

Einnahmen und Ausgaben eines Monats oder Jahres, mit Ringdiagramm nach
Kategorie — siehe [Weboberfläche](#weboberfläche).

```bash
curl -s "$BASE/auswertung?zeitraum=monat&p=2026-07"
curl -s "$BASE/auswertung?zeitraum=jahr&p=2026"
```

Unbrauchbare Parameter fallen still auf den laufenden Monat zurück; die Seite
ist eine Anzeige und beantwortet einen Tippfehler nicht mit `422`.

### `GET /neu`

Formular für Buchung und Belegupload — siehe [Weboberfläche](#weboberfläche).

### `GET /pruefen` und `GET /pruefen/{attachment_id}`

Warteschlange der Belege ohne Buchung, und die Prüfseite dazu — siehe
[Weboberfläche](#weboberfläche).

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

### `GET /api/receipts/{id}/image`

Liefert das Belegbild aus, `inline`. **Liegt hinter dem Token wie alles unter
`/api`** — ein Kassenbon zeigt Uhrzeit, Filiale und die letzten Kartenziffern,
und bei `BIND_ADDR=0.0.0.0` hinge er sonst am ganzen LAN.

```bash
curl -s $BASE/api/receipts/019fde70-7eb4-72d0-af1e-99fd980bf9b5/image \
  -H "Authorization: Bearer $TOKEN" -o bon.jpg
```

`404`, wenn der Beleg unbekannt ist **oder** die Retention das Bild schon
geräumt hat (`file_path IS NULL`) — die DB-Zeile lebt dann weiter, nur die Datei
ist weg.

Deshalb holt die Prüfseite das Bild per `fetch` und hängt es als Blob-URL ins
`<img>`: ein `src`-Attribut kann keinen `Authorization`-Header mitschicken.

### `GET /api/receipts/{id}/lines`

Positionsvorschläge aus dem OCR-Ergebnis, gleich im Wörterbuch aufgelöst. Wird
bei jedem Aufruf neu gerechnet und nirgends gespeichert.

```bash
curl -s $BASE/api/receipts/019fde70-7eb4-72d0-af1e-99fd980bf9b5/lines \
  -H "Authorization: Bearer $TOKEN"
```

```json
{
  "attachment_id": "019fde70-7eb4-72d0-af1e-99fd980bf9b5",
  "ocr_status": "needs_review",
  "parsed": true,
  "merchant": "Lidl",
  "total_cents": 2082,
  "total_confident": true,
  "slope_deg": 2.11,
  "lines": [
    {
      "raw_name": "Bio Ingwer",
      "total_cents": 117,
      "credit": false,
      "qty": "0.170",
      "unit_price_cents": 690,
      "position": 0,
      "category": null,
      "suggestions": [],
      "name_conf": 0.93,
      "name_uncertain": false
    }
  ]
}
```

`total_cents` ist überall der **gedruckte** Betrag, immer positiv — das
Vorzeichen entsteht erst aus `credit`, und das ist eine Entscheidung des
Menschen auf der Prüfseite. `credit` ist nur der Vorschlag dafür: gesetzt, wo
ein Minus gedruckt stand oder wo die Positionen sonst nicht auf die Endsumme
aufgehen.

`total_confident: false` heißt, dass die Positionen auf die erkannte Endsumme
nicht aufgehen — meist ein verlesener Betrag. Der Wert kommt trotzdem mit, weil
die Differenz auf der Prüfseite die schnellste Fehlermeldung dafür ist.

`name_conf` ist die **schlechteste** Wortkonfidenz in `raw_name` — Minimum, weil
ein einzelnes kaputtes Wort die Bezeichnung unbrauchbar macht und ein Mittelwert
es wegmitteln würde. `name_uncertain` ist der Vergleich gegen eine an echten Bons
gemessene Schwelle (0,75); die Prüfseite umrandet solche Felder rot.

> Das heißt „hier war sich die Engine unsicher", **nicht** „hier steht etwas
> Falsches" — und umgekehrt ist ein fehlendes Kennzeichen keine Zusicherung:
> `GroBe` statt „Große" wird mit 0,83 gemeldet und bleibt unmarkiert. Herleitung
> der Schwelle in [CLAUDE.md](CLAUDE.md#unsicher-gelesene-bezeichnungen).

`parsed: false` ist kein Fehler: dann liegt kein lesbares `ocr_raw` vor, etwa
weil `OCR_URL` leer ist und `NoopOCR` greift.

### `POST /api/receipts/{id}/booking`

Bucht einen geprüften Beleg: legt die Buchung an, verknüpft sie mit dem
Attachment und setzt `ocr_status='done'` — in dieser App heißt das **„von einem
Menschen geprüft"**, nicht „OCR ist durchgelaufen".

```bash
curl -s -X POST $BASE/api/receipts/019fde70-7eb4-72d0-af1e-99fd980bf9b5/booking \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
        "merchant": "Lidl",
        "amount_cents": -2082,
        "payment_method": "Kreditkarte",
        "line_items": [
          {"name": "Bio Ingwer",     "category": "Gemüse", "total_cents": -117},
          {"name": "Lachsfilet",     "category": "Fisch",  "total_cents": -599},
          {"name": "Restbetrag",                            "total_cents": -1366}
        ]
      }'
```

Kein `Idempotency-Key` nötig: der **sha256 des Bildes** ist die `external_id`
unter `source='receipt'`. Ein zweites Absenden liefert `200` mit der bestehenden
Buchung statt einer zweiten.

**Positionen sind freiwillig, aber wenn sie da sind, müssen sie aufgehen:**
`sum(line_items.total_cents) == amount_cents`, sonst `422`. Ohne diese Klammer
fällt eine vergessene Zeile erst Monate später in einer Auswertung auf. Wer nur
Teile einzeln erfassen will, nimmt auf der Prüfseite „Restbetrag als Position".

**Auf das Vorzeichen vom Bon ist kein Verlass.** Eine Position ist negativ
(kostet), eine Gutschrift positiv (Pfandrückgabe, Rabatt, Coupon) — EDEKA, REWE
und Lidl drucken alle Beträge ohne Vorzeichen, Netto dagegen mit.

### `GET /api/aliases/lookup`

Schlägt Bon-Bezeichnungen im Wörterbuch nach. Mehrere `name`-Parameter werden in
**einer** Abfrage aufgelöst.

```bash
curl -s -G $BASE/api/aliases/lookup \
  -H "Authorization: Bearer $TOKEN" \
  --data-urlencode "name=BADEJUNCE SCH" \
  --data-urlencode "name=MÜSLI" \
  --data-urlencode "merchant=Lidl"
```

```json
{
  "results": {
    "BADEJUNCE SCH": {
      "key": "BADEJUNCE SCH",
      "exact": null,
      "suggestions": [
        {
          "alias": { "raw_name": "BADEJUNGE SCH", "category": "Käse", "origin": "manual" },
          "score": 0.647
        }
      ]
    },
    "MUESLI": {
      "key": "MUESLI",
      "exact": { "raw_name": "MUESLI", "category": "Cerealien", "origin": "manual" },
      "suggestions": []
    }
  }
}
```

Der Schlüssel im Ergebnis ist der **normalisierte** Name, nicht der eingereichte
Rohtext. `exact` setzt die Kategorie, `suggestions` ausdrücklich nicht — siehe
[Wörterbuch](#wörterbuch).

### `POST /api/aliases`

Legt einen Eintrag an oder korrigiert ihn. Immer `origin='manual'` und
**bestätigt** — über diesen Weg kommt nur Handarbeit herein, und die
überschreibt auch einen bestehenden bestätigten Eintrag (du korrigierst dich
selbst).

```bash
curl -s -X POST $BASE/api/aliases \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"raw_name": "BADEJUNGE SCH.", "category": "Käse", "merchant": null}'
```

`merchant: null` heißt „gilt bei allen Händlern" und ist der Normalfall. Einen
Wert setzt man nur, wenn dieselbe Abkürzung bei zwei Händlern Verschiedenes
bedeutet. `raw_name` wird serverseitig normalisiert; bleibt dabei nichts übrig
(`"..."`), ist das ein `422`.

### `POST /api/aliases/classify`

Lässt unbekannte Bon-Bezeichnungen vom Sprachmodell einsortieren. Bereits
bekannte werden serverseitig übersprungen.

```bash
curl -s -X POST $BASE/api/aliases/classify \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"names": ["BADEJUNGE SCH.", "Bio Ingwer"], "merchant": "Lidl"}'
```

```json
{
  "requested": 2,
  "skipped": 0,
  "classified": 2,
  "undecided": 0,
  "model": "claude",
  "results": [
    {
      "raw_name": "BADEJUNGE SCH",
      "category": "Käse",
      "merchant": null,
      "origin": "llm",
      "confirmed_at": null
    }
  ]
}
```

Die Antworten sind **Vorschläge**: `confirmed_at` ist `NULL`, und unbestätigte
Einträge lösen nicht auf — auf der Prüfseite erscheinen sie als anklickbarer
Chip, nicht als gesetzte Kategorie. Ein Klick darauf legt sie über
`POST /api/aliases` bestätigt an.

Ohne gesetzten `ANTHROPIC_API_KEY` antwortet der Endpunkt mit `503`; alles
andere läuft unverändert weiter.

**Nach draußen gehen ausschließlich die Bezeichnungen und der Händlername** —
kein Bild, kein Betrag, kein Zeitpunkt.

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

Fünf Seiten, alle ohne Token erreichbar:

| Seite                | Zweck                                                    |
| -------------------- | -------------------------------------------------------- |
| `/`                  | Die letzten 50 Buchungen mit Kategorie, read-only          |
| `/auswertung`        | Monat/Jahr: Kennzahlen, Ring nach Kategorie, zwölf Monate  |
| `/neu`               | Buchung anlegen und Belegbilder hochladen                 |
| `/pruefen`           | Warteschlange: Belege, zu denen noch keine Buchung gehört |
| `/pruefen/{id}`      | Bild links, Positionstabelle rechts, bestätigen und buchen |

Alle Seiten sind **Clients der eigenen API**, kein zweiter Schreibweg. Sie
liefern nur Markup; angelegt wird per `fetch` gegen `/api/*` mit
`Authorization: Bearer …`.

> Wer hier ein serverseitiges Formular-POST auf eine offene Web-Route ergänzt,
> macht Schreibzugriffe für jeden auf, der die Seite erreicht — bei
> `BIND_ADDR=0.0.0.0` ist das das ganze LAN.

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

### Kategorie und Detail-Fenster

Jede Buchung trägt eine **Kategorie** — das Fach für den ganzen Beleg
(`Lebensmittel`, `Restaurant`, `Drogerie`, …). Was die einzelne Bonposition ist,
heißt dagegen **Warengruppe** (`Käse`, `Obst`) und kommt aus dem
[Wörterbuch](#wörterbuch). Zwei Wörter für zwei Ebenen, die nie ein Topf werden
dürfen; warum, steht in [CLAUDE.md](CLAUDE.md#kategorie-und-warengruppe).

| | Kategorie | Warengruppe |
| -------- | --------------- | ----------- |
| Beispiel | `Lebensmittel`  | `Käse`      |
| Gilt für | die ganze Buchung | eine Bonzeile |
| Zu sehen | Buchungsliste   | Detail-Fenster, Prüfseite |

Die Kategorie wird auf `/neu` und auf der Prüfseite gesetzt. Das Feld ist
Freitext mit `datalist`; die Liste kommt aus `app/services/categories.py` und
wächst um alles, was schon einmal vergeben wurde.

Der **Händlername schlägt vor**: „Lidl Dienstleistung GmbH" → `Lebensmittel`,
„dm-drogerie markt" → `Drogerie`. Wie das gedruckte Minus beim
Gutschrift-Häkchen ist das ein Vorschlag und keine Wahrheit — er landet nur in
einem leeren Feld und ist überschreibbar. Neue Händler ergänzt man in
`MERCHANT_CATEGORIES`.

In der Buchungsliste ist jede Zeile **mit Elementen** anklickbar (Maus,
`Tab` + `Enter`) und öffnet ein Fenster mit allen Elementen samt Warengruppe,
Menge, Einzelpreis und Summe. Zeilen ohne Elemente reagieren nicht.

> **Element** ist der Oberflächenbegriff für das, was im Code `line_items`
> heißt. Bewusst nicht „Artikel": Pfand, Rabatt, Coupon und Leergut stehen
> genauso in der Liste und sind keine Artikel.

Nachträglich ändern lässt sich beides nicht: es gibt keinen Änderungsweg für
Buchungen, nur den beim Anlegen.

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

OCR läuft als **eigener Compose-Dienst** (`ocr/`) mit docTR und wird über
`OCR_URL` angesprochen. Die App selbst enthält keine Bildverarbeitung — damit
bleibt das api-Image frei von OpenCV und Torch. Ist `OCR_URL` leer, greift
`NoopOCR` und Uploads landen auf `skipped`; die Anwendung läuft dann vollständig
ohne den Dienst weiter.

> **Der OCR-Dienst darf nie einen Port nach außen bekommen.** Er hört nur im
> Compose-Netz und hat bewusst keine eigene Authentifizierung, und ein Beleg
> zeigt Uhrzeit, Filiale und die letzten Kartenziffern.

Statuswerte: `pending` → `needs_review` | `skipped` | `failed`, und `done`
ausschließlich durch das Buchen auf der Prüfseite. Eine Engine kann `done`
**nicht** setzen — `OCRResult.__post_init__` wirft. Sonst würde die Retention
Bilder wegräumen, bevor sie jemand angesehen hat.

Die Verarbeitung läuft über FastAPI-`BackgroundTasks`; die Funktionen in
`app/ocr/tasks.py` nehmen nur IDs entgegen und öffnen ihre eigene Session, sind
also unverändert von einem echten Worker aufrufbar.

### Engine-Wahl: gemessen, nicht geschätzt

Vier Kandidaten an **7 echten Bons mit 50 Preiszeilen**. Maß ist nicht
Zeichengenauigkeit, sondern *wie viele Artikelzeilen bekommen sauber ihren Preis
zugeordnet* — Verleser fängt das Wörterbuch ohnehin ab.

| Engine    | Preiszeilen | Drehung richtig | Image   | RAM     |
| --------- | ----------- | --------------- | ------- | ------- |
| **docTR** | **48/50**   | **7/7**         | 2500 MB | 1958 MB |
| PaddleOCR | 42/50       | 4/7             | 2620 MB | 1609 MB |
| RapidOCR  | 41/50       | 2/7             | 965 MB  | 797 MB  |
| Tesseract | 30/50       | 7/7             | 392 MB  | 84 MB   |

docTR ist auf **jedem einzelnen Bon ≥ jeder anderen Engine**. Die zweite Spalte
ist mehr als die Bildlage: bei RapidOCR und PaddleOCR überlappen die
Konfidenzbereiche für richtige und falsche Ausrichtung vollständig — sie sind
sich bei Unsinn genauso sicher wie bei Text, und damit fehlt später jedes Signal
dafür, wann ein Beleg schlecht gelesen wurde.

Das Messgerüst bleibt lauffähig, die vollständige Auswertung steht in
[`tools/ocr-bakeoff/ERGEBNIS.md`](tools/ocr-bakeoff/ERGEBNIS.md):

```bash
docker compose exec api python tools/ocr-bakeoff/export_groundtruth.py
cd tools/ocr-bakeoff && ./run.sh doctr && python3 compare.py
```

Ein Beleg braucht auf dieser Maschine rund **2,3 s**.

---

## Zeilenparser

`app/services/receipt_lines.py` macht aus `ocr_raw` Positionsvorschläge, die
[`GET /api/receipts/{id}/lines`](#get-apireceiptsidlines) ausliefert. Nichts
davon wird gespeichert: `ocr_raw` ist dauerhaft, die Ableitung damit jederzeit
reproduzierbar, und jeder Aufruf rechnet neu (20–30 ms pro Beleg, gegen 2,3 s
für die Erkennung selbst).

**Entzerren statt Toleranz aufbohren.** docTR liefert achsenparallele Kästen,
der Zeilenwinkel steht also nicht im Ergebnis. Ein schief gehaltener Bon
verschiebt den Preis gegenüber dem Namen umso weiter, je breiter die Zeile ist:
auf dem Lidl-Bon 37,8 px bei 34 px Toleranz — die letzte Position verliert ihren
Betrag. Das ist keine versetzte Preisspalte, sondern 2,7° Schräglage; nach
Entzerrung bleiben 3,6 px. Gemessen über alle Bons mit `ocr_raw`: **32/37
Preiszeilen ohne, 37/37 mit**. Entzerrt wird in den Koordinaten (`y − slope·x`),
nie im Bild.

**Die Summe wählt die Summenzeile.** Ein Bon hat mehrere Zeilen, die nach
Endsumme aussehen, und beide naheliegenden Regeln sind nachweislich falsch: Lidl
druckt `zu zahlen 20,82` und danach nochmal `Summe … 20,82` in der MwSt-Tabelle
(also nicht die letzte), EDEKA druckt `Summe 14,60`, `Rabattcoupon 1,40`,
`SUMME 13,20` (also nicht die erste). Deshalb entscheidet die Arithmetik:
Kandidat ist der letzte, auf den die Positionen darüber aufgehen.

Dieselbe Rechnung setzt das Gutschrift-Häkchen, wo keins gedruckt ist — fehlt
genau eine Gutschrift, ist die Abweichung exakt ihr Doppeltes.

`tests/fixtures/ocr/` enthält zwei echte `ocr_raw` als Regressionsbasis.

---

## Wörterbuch

`product_aliases` beantwortet genau eine Frage: was ist `BADEJUNGE SCH.`
eigentlich? Antwort ist eine **Warengruppe** (`Käse`), kein Produktname — der
Beleg zeigt weiterhin den Rohtext, so wie er gedruckt wurde.

> Die Spalte heißt `category`, und die API-Felder heißen es auch. Die Ebene
> darüber — `Lebensmittel` für den ganzen Beleg — heißt in der Oberfläche
> [Kategorie](#kategorie-und-detail-fenster). Zwei Wörter, zwei Ebenen, dieselbe
> Spaltenbezeichnung; die Begründung steht in
> [CLAUDE.md](CLAUDE.md#kategorie-und-warengruppe).

Es wird von Hand gefüllt und wächst mit jedem geprüften Beleg. Das ist der
Grund, warum kein Vision-Modell pro Beleg läuft: ein Haushalt kauft im Kreis,
das Wörterbuch sättigt nach 20–30 Belegen.

**Normalisiert schreiben, roh anzeigen.** `raw_name` steht immer normalisiert in
der DB, und normalisiert wird ausschließlich in
`app/services/aliases.py:normalize()`:

```
NFKC → Großbuchstaben → Umlaute falten (Ä→AE, Ö→OE, Ü→UE, ß→SS)
     → Whitespace-Ketten zu einem Leerzeichen → Satzzeichen an den Rändern weg
```

Umlaute werden gefaltet, weil Thermodrucker inkonsistent sind — derselbe Artikel
erscheint als `MÜSLI` und als `MUESLI`. Wer an einer zweiten Stelle
normalisiert, produziert Einträge, die nie wieder getroffen werden und in der
Tabelle trotzdem korrekt aussehen.

**Exakt und bestätigt setzt die Kategorie. Alles andere ist ein Vorschlag.**

| Zustand des Eintrags                     | Auf der Prüfseite                    |
| ---------------------------------------- | ------------------------------------ |
| exakter Schlüssel, `confirmed_at` gesetzt | Kategorie steht drin, grünes Häkchen |
| exakter Schlüssel, `confirmed_at` NULL    | anklickbarer Chip (🤖 bei `origin='llm'`) |
| unscharfer Treffer ab Ähnlichkeit 0,45    | anklickbarer Chip mit Prozentwert    |
| kein Treffer                              | leeres Feld                          |

Eine falsche Zuordnung kategorisiert *still* falsch; einen Nicht-Treffer sieht
man sofort. Deshalb löst ein unbestätigter Eintrag nicht auf, auch wenn er den
Schlüssel exakt trifft — sonst bekäme eine Modellvermutung das grüne Häkchen,
als hätte ein Mensch sie abgesegnet.

Unscharf gesucht wird über `pg_trgm`, Schwelle **0,45** statt des pg_trgm-Defaults
von 0,30 — der ist für Artikelnamen zu locker. Nicht jeder Verleser wird
aufgefangen: `GroBe` → `Große` liegt bei 0,72, `Volikombrotche` →
`Vollkornbrötchen` bei 0,22 und damit darunter.

### Vorschläge per Sprachmodell

[`POST /api/aliases/classify`](#post-apialiasesclassify) schickt Bezeichnungen
ohne Eintrag an `claude-haiku-4-5` und schreibt die Antworten als Vorschläge.
Auf der Prüfseite gibt es dafür den Knopf **„Unbekannte einsortieren"**.

Der Schritt braucht **keinen neuen Lesepfad**: er schreibt in
`product_aliases`, und die Prüfseite fragt die Tabelle ohnehin ab.

**Das Vokabular kommt von dir, nicht vom Modell.** Die Kategorienliste, die das
`enum` der Modellantwort begrenzt, besteht nur aus **bestätigten** Einträgen —
sonst setzte sich das Modell nach einem Lauf sein eigenes Vokabular und wäre
beim nächsten darauf festgenagelt. Solange weniger als fünf bestätigte
Kategorien existieren, darf es frei benennen; darunter schützt die Beschränkung
nichts und verhindert nur jede Zuordnung.

Praktisch heißt das für den Anfang: die ersten Vorschläge kommen frei benannt,
du bestätigst per Klick, was passt — und ab der fünften bestätigten Kategorie
hält sich das Modell an deine Liste.

Größenordnung: rund **8 Cent pro 1000 Bezeichnungen** (Opus 5: 38 Cent), bei
~50 Namen pro Aufruf. Ein Haushalt produziert über die Lebensdauer der App ein
paar hundert — die Kostenfrage entscheidet hier also nichts. Deshalb kein
Prompt-Caching (der Systemprompt liegt weit unter der Mindestlänge, die Haiku 4.5
zum Cachen braucht) und keine Batch-API (50 % Rabatt auf einen zweistelligen
Cent-Betrag rechtfertigen kein Polling).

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

> **Solange nichts gebucht ist, räumt der Cleanup nichts ab.** Löschbar ist
> ausschließlich `done`, und `done` setzt allein das Buchen auf der Prüfseite.
> `needs_review` (docTR gelaufen), `skipped` (`NoopOCR`) und `failed` (Dienst
> weg) sind alle nicht löschbar — aus keinem davon ist der Beleg fertig
> verarbeitet.
>
> Das ist keine Konvention, sondern erzwungen: die löschbaren Status stehen als
> `DELETABLE_OCR_STATUSES` in `app/services/retention.py`, `pending` und
> `needs_review` als `PROTECTED_OCR_STATUSES` daneben, und ein Assert auf
> Modulebene verhindert, dass sich die Mengen je überschneiden. Deshalb braucht
> die Retention keine zusätzliche Bedingung für ungeprüfte Bilder: die Prüfseite
> braucht das Bild, und solange niemand geprüft hat, steht der Beleg nicht auf
> `done`.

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

226 Tests. Abgedeckt: Idempotenz von `POST /api/expenses`,
sha256-Duplikaterkennung beim Upload, Auth (401 ohne und mit falschem Token),
kaufmännische Cent-Rundung, Paginierung samt stabiler Sortierung, die
Retention-Regeln inklusive der Zusicherung, dass geschützte Status nicht
löschbar sind, die Summenklammer beim Buchen, Normalisierung und
Vorrangregel im Wörterbuch, der Zeilenparser (Regeln an gebauten Seiten plus
zwei echte `ocr_raw` als Regressionsbasis) und die LLM-Klassifizierung.

> **Kein Test spricht mit einem externen Dienst.** `tests/conftest.py` leert
> `OCR_URL` und `ANTHROPIC_API_KEY` hart, unabhängig davon, was in `.env` steht:
> sonst schickte jeder Testupload sein Bild an den echten docTR-Dienst (53 s
> statt 19 s Laufzeit) und jeder Klassifizierungstest kostete Geld. Wo ein
> OCR- oder LLM-Ergebnis gebraucht wird, steht ein Doppel im Test.

Mit `TEST_DATABASE_URL` lässt sich eine abweichende Test-DB setzen.

---

## Nicht enthalten

Bankanbindung, PayPal, Splitwise, Kategorien-Verwaltung, Budgets, Multi-User,
Reverse Proxy. Ebenso: Ändern und Löschen von Buchungen, und das Abrufen einer
einzelnen Buchung.

Die Struktur ist dafür offen: neue Importquellen bekommen einen neuen
`source`-Wert statt einer neuen Tabelle, Engines hängen sich an
`get_ocr_engine()` bzw. `get_classifier()`, und `attachments.transaction_id` ist
bewusst `NULL`-bar, damit ein Beleg vor seiner Buchung existieren kann.

Nicht vorauseilend anfangen — die Offenheit ist der Punkt, nicht die
Implementierung.
