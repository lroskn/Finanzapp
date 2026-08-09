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

## Kategorie und Warengruppe

Die Spalte `category` gibt es zweimal im Datenmodell und sie meint zwei
verschiedene Dinge. Die Oberfläche hat dafür **zwei Wörter**, und die werden
nie vermischt:

| | **Kategorie** | **Warengruppe** |
| --------- | ----------------------- | ------------------------- |
| Frage     | Was war das für ein Einkauf? | Was ist `BADEJUNGE SCH.`? |
| Antwort   | `Lebensmittel`          | `Käse`                    |
| Hängt an  | der ganzen Buchung      | einer einzelnen Position  |
| Spalte    | `transactions.category` | `line_items.category`, `product_aliases.category` |
| Vokabular | `app/services/categories.py` | `product_aliases`, per Hand gewachsen |
| Code      | `app/services/categories.py` | `app/services/aliases.py` |

**Beide Spalten heißen in der DB `category`.** Das ist kein Versehen und wird
auch nicht per Migration repariert: Code und API sind englisch, die Labels
deutsch — genau wie `merchant`/„Händler" oder `payment_method`/„Zahlart". Wer im
Code arbeitet, hält die Ebenen am *Tabellennamen* auseinander, nicht am
Spaltennamen. Ein Rename hieße API-Bruch für null Gewinn.

Der Grund für die Trennung der Vokabulare ist nicht Ordnungsliebe:
`aliases.known_categories()` füttert nicht nur eine `datalist`, sondern auch das
`enum` der LLM-Klassifizierung. Stünde `Lebensmittel` darin, böte das Modell es
für einzelne Bonzeilen an — ein Wert, der für eine Position nie richtig ist und
den aus der Tabelle niemand mehr entfernt.

> Im Prompt und in den Docstrings der Alias- und LLM-Schicht steht weiterhin
> „Kategorie", wo Warengruppen gemeint sind. Das ist bewusst nicht
> nachgezogen — der Prompt ist gegen echte Modellantworten eingestellt, und ein
> Wort darin zu tauschen ändert Verhalten, das gemessen wurde.

### Kategorie (Buchungsebene)

`transactions.category` ist Freitext mit `datalist`, gefüllt aus
`BASE_CATEGORIES` **plus allem, was schon vergeben ist** — wer etwas Neues
tippt, hat es damit angelegt. Eine Kategorienverwaltung gibt es weiterhin nicht
(siehe „Bewusst nicht gebaut"), und sie wird hier auch nicht durch die
Hintertür nachgereicht.

`MERCHANT_CATEGORIES` schlägt aus dem Händlernamen vor. Das ist ein
**Vorschlag** im selben Rang wie das gedruckte Minus beim Gutschrift-Häkchen:
er landet ausschließlich in einem *leeren* Feld, und wer selbst etwas eingetragen
hat, behält es.

Der Abgleich läuft im Browser (`App.guessCategory` in `base.html`), die Tabelle
steht in Python. Zwei Konsequenzen für die Schlüssel dort, beide erzwungen durch
`tests/test_categories.py`:

- **klein und ASCII** (`mueller`, nicht `Müller`). Der Browser faltet
  Kleinschreibung und `ä/ö/ü/ß`, sonst nichts. Das ist bewusst **nicht**
  `aliases.normalize()` — ein Vorschlag darf sich verfehlen, ein
  Wörterbuchschlüssel nicht, und eine zweite Kopie von `normalize()` in JS wäre
  genau der Driftfall, den das Wörterbuch nicht verträgt.
- **ganze Wörter.** Dieselbe Regel wie bei den Stoppwörtern im Zeilenparser:
  als Präfix schluckt `dm` jedes „Edmund" und `jet` jedes „Jetzt".

Nachträglich änderbar ist die Kategorie nicht — es gibt überhaupt keinen
Änderungsweg für Buchungen. Wer einen bräuchte, baut `PATCH /api/expenses/{id}`
und muss dann entscheiden, wie die offene Startseite an einen Token kommt.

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

**Unbestätigt heißt Vorschlag, auch bei exakt gleichem Schlüssel.**
`lookup_many()` gibt einen Eintrag mit `confirmed_at IS NULL` deshalb nicht als
`exact` zurück; er fällt in die unscharfe Suche und erscheint dort mit
Ähnlichkeit 1,0 (`similarity(x, x)` ist auch bei kurzen Namen exakt 1). Ohne
diese Trennung setzte eine LLM-Vermutung die Kategorie und bekäme auf der
Prüfseite das grüne Häkchen, als hätte ein Mensch sie abgesegnet — genau der
stille Fehler, den das Bestätigungskonzept verhindern soll. `resolve()` und
`resolve_many()` bleiben roh und liefern beides; die Trennung sitzt in
`lookup_many()`, weil dort die Oberfläche bedient wird.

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

- **Ein unscharfer Treffer ist ein Vorschlag, keine Auflösung.** Exakt **und
  bestätigt** setzt die Kategorie; alles andere landet auf der Prüfseite und
  wartet auf einen Klick.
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

## Zeilenparser

`app/services/receipt_lines.py` macht aus `ocr_raw` Positionsvorschläge, die
`GET /api/receipts/{id}/lines` ausliefert und die Prüfseite in die Tabelle
schreibt.

Er liegt **nicht** in `app/ocr/`, obwohl der Vertrag dort steht:
`tools/ocr-bakeoff/harness/metric.py` importiert aus `app/ocr/base.py`, und ein
Parser in Reichweite des Messgerüsts wird früher oder später von ihm benutzt —
dann misst der Bake-off den Parser statt der Engine. `metric.py:group_rows()`
bleibt absichtlich dumm und wird nicht nachgebessert.

Nichts wird gespeichert, jeder Aufruf rechnet neu (20–30 ms pro Beleg auf
dieser Maschine, gegen 2,3 s für die Erkennung selbst). `ocr_raw` ist dauerhaft,
die Ableitung damit reproduzierbar; ein gespeichertes Ergebnis wäre ein dritter
Zustand zwischen „nichts" und „Buchung" und müsste bei jeder Verbesserung
ungültig gemacht werden.

### Entzerren statt Toleranz aufbohren

docTR liefert mit `assume_straight_pages` **achsenparallele** Kästen — der
Zeilenwinkel, den `OCRWord.quad` vorsieht, steht also nicht drin und muss aus
dem Layout geschätzt werden.

Ein schief gehaltener Bon verschiebt den Preis gegenüber dem Namen umso weiter,
je breiter die Zeile ist. Auf dem Lidl-Bon sind das 37,8 px bei einer Toleranz
von 34 px — die letzte Position verliert ihren Betrag. Das ist **keine**
versetzte Preisspalte, sondern 2,7° Schräglage; nach Entzerrung bleiben 3,6 px.
Gemessen über alle Bons mit `ocr_raw`: 32/37 Preiszeilen ohne, 37/37 mit.

Entzerrt wird in den **Koordinaten** (`y − slope·x`), nie im Bild:
`ocr/preprocess.py` bleibt die eine Vorverarbeitung, sonst misst der Bake-off
etwas anderes als der Betrieb.

Die Neigung schätzt ein Konsensverfahren über weit auseinanderliegende
Wortpaare. Zwei Eigenschaften sind nicht verhandelbar:

- **Vertikale Überlappung ist Pflicht.** Sonst findet die Suche eine zweite,
  genauso konsistente Lösung — Name aus Zeile *i* mit Preis aus Zeile *i+1*.
  Die kostete auf einem EDEKA-Bon 6 von 8 Zeilen (−4,36° statt −1,00°).
- **Bei Gleichstand wird nicht gedreht.** Eine zu Unrecht angenommene Neigung
  ordnet *jede* Zeile falsch zu, eine unterlassene nur die grenzwertigen. Ein
  früherer Schätzer über die Schärfe des y-Histogramms tat genau das und las
  einen völlig geraden Bon komplett falsch.

### Was eine Position ist

- **Name = alles links vom ersten Betrag.** Rechts steht die Steuerklasse
  (`A`, `*B`, `AW`); im Wörterbuchschlüssel würde sie denselben Artikel bei
  anderer Steuerklasse unauffindbar machen.
- **Mengenzeilen** (`1,448 kg x 2,29 EUR/kg`) hängen an der Zeile darüber.
  Erkennungsmerkmal: führende Ziffer **und** Mal-Zeichen **und** kein Wort, das
  keine Einheit ist. Die dritte Bedingung ist die wichtige — Five Guys druckt
  `1x Bacon Cheeseburger`, und ohne sie verschwände jede Position dieses Bons.
- **Zwei Beträge in einer Zeile**: rechts steht die Summe, links der
  Einzelpreis (`Vollkornbrötche 0,49 x 2  0,98`). Menge 1 wird nicht erfunden.
- **Zahlungs- und MwSt-Zeilen** zählen nicht mit. Sie stehen bei Lidl *vor* der
  letzten Zeile, die „Summe" heißt, und würden den Beleg verdoppeln.
- Stoppwörter treffen **ganze Wörter**, nie Präfixe: `BAR` dürfte sonst
  `Barilla`, `BON` dürfte `BONBONS` schlucken.

### Die Summe wählt die Summenzeile

Ein Bon hat mehrere Zeilen, die nach Endsumme aussehen, und beide naheliegenden
Regeln sind nachweislich falsch: Lidl druckt `zu zahlen 20,82` und danach
nochmal `Summe … 20,82` in der MwSt-Tabelle (also nicht die letzte), EDEKA
druckt `Summe 14,60`, `Rabattcoupon 1,40`, `SUMME 13,20` (also nicht die
erste).

Deshalb entscheidet die Arithmetik: Kandidat ist der **letzte**, auf den die
Positionen darüber aufgehen. Geht keiner auf, kommt der letzte trotzdem mit,
markiert als `total_confident: false` — auf einem EDEKA-Bon las docTR `1,71`
statt `11,71`, und die Differenz auf der Prüfseite ist die schnellste
Fehlermeldung, die es dafür gibt.

Dieselbe Rechnung setzt das Gutschrift-Häkchen, wo keins gedruckt ist: fehlt
genau eine Gutschrift, ist die Abweichung **exakt ihr Doppeltes**. Findet sich
dafür eine passende Position, ist das keine Schlüsselwort-Vermutung, sondern
Arithmetik. Eine Gutschrift in Höhe der Endsumme wird ausgeschlossen — sonst
„löst" der Zweig eine falsch abgegrenzte Zeilenliste auf, statt sie durchfallen
zu lassen.

Eine Schlüsselwortliste für Gutschriften gibt es bewusst **nicht**: derselbe
Netto-Bon druckt `Leergut 1,50 EUR EW  1,50` als Belastung und
`EW-Leergut 19%  -0,25` als Rückgabe. Ein gedrucktes Minus zählt nur, wenn es
im selben Token steht wie der Betrag — Lidl streut einzelne Bindestriche als
eigene Wörter über den Bon.

### Vorbefüllen ist sicher, weil die Summenklammer existiert

Die Prüfseite füllt die Tabelle ungefragt, sofern kein Entwurf im
`localStorage` liegt (Handarbeit wird nie überschrieben; dafür gibt es den
Knopf „Vorschlag neu laden"). Das ist vertretbar, weil ein Parser, der sich
verzählt, an `sum(line_items) == amount_cents` hängenbleibt und 422 bekommt.
Zurückhaltung würde nichts schützen, nur Tipparbeit erzeugen.

Der Endpunkt löst die Positionen gleich im Wörterbuch auf (`lookup_many()`,
ein SELECT für den ganzen Beleg). Exakt setzt die Kategorie, unscharf bleibt
Vorschlag — dieselbe Regel wie überall. Nicht jeder Verleser wird aufgefangen:
`GroBe` → `Große` liegt bei 0,72, `Volikombrotche` → `Vollkornbrötchen` bei
0,22 und damit unter der Schwelle.

### Unsicher gelesene Bezeichnungen

`ParsedLine.name_conf` ist die **schlechteste** Wortkonfidenz im Namen; liegt
sie unter `NAME_CONF_THRESHOLD`, liefert der Endpunkt `name_uncertain: true`
und die Prüfseite umrandet das Feld rot.

Minimum, nicht Mittelwert: gefragt ist „steckt hier ein Verleser drin?", und
dafür zählt das schwächste Glied. `BIO TEEKCOLDAFRE.` liegt im Mittel bei 0,64,
das kaputte Wort selbst bei 0,28 — der Mittelwert mittelt genau das Signal weg.
Gemessen wird derselbe Ausschnitt wie bei `raw_name`, also alles **links vom
ersten Betrag**: die Steuerklasse rechts wird auf Thermopapier regelmäßig
schlecht gelesen und hätte jede zweite Zeile grundlos rot gefärbt.

Die Schwelle ist gemessen, nicht gewählt — 37 Positionen aus den fünf Bons mit
`ocr_raw`, jede von Hand gegen den Druck gelabelt (16 verlesen, 21 korrekt):

| Schwelle | erkannt | Fehlalarm | rot auf sauberen Bons |
| -------- | ------- | --------- | --------------------- |
| 0,60     | 8/16    | 0/21      | 0                     |
| 0,70     | 10/16   | 2/21      | 0                     |
| **0,75** | **12/16** | **2/21** | **0**                |
| 0,80     | 14/16   | 3/21      | 1                     |
| 0,85     | 16/16   | 4/21      | 1                     |

0,75 schlägt 0,70 klar: zwei Treffer mehr bei gleicher Fehlalarmzahl. Nach oben
ist Schluss wegen der **letzten Spalte**, nicht wegen der Trefferquote — ab 0,80
bekommt der fehlerfrei gelesene Müller-Bon einen roten Kasten (`PFAND` liegt
dort auf exakt 0,75, deshalb ist der Vergleich `<` und nicht `<=`). Eine
Markierung, die auch auf sauberen Belegen aufleuchtet, wird nach drei Belegen
ignoriert und verdeckt dann die echten Fälle mit.

Zwei Dinge, die das Verfahren **nicht** kann und die man wissen muss:

- Es findet **niedrige Konfidenz, nicht Fehler.** `GroBe` statt „Große" liegt
  bei 0,83 und bleibt unmarkiert — docTR ist sich dort sicher und irrt trotzdem.
  Ein fehlendes Kennzeichen ist keine Zusicherung.
- Kurze Funktionswörter ziehen das Minimum, ohne falsch zu sein: in
  `Lachsfilet mit Haut -` liegt `mit` bei 0,62. Geprüft und verworfen wurde
  deshalb, reine Satzzeichen-Token aus dem Minimum zu nehmen — auf den echten
  Bons treibt das nur eine einzige Zeile, und die ist eine Mengenzeile und
  ohnehin keine Position. Die Sonderregel hätte nichts gebracht.

Die Schwelle wird **serverseitig** angewandt. Die Prüfseite bekommt einen
fertigen Boolean, damit die gemessene Zahl nicht in JS ein zweites Mal steht
und dort abdriftet. Die Markierung verschwindet, sobald jemand das Feld
anfasst — angefasst heißt geprüft —, und sie wandert in den `localStorage`-
Entwurf mit, sonst wäre sie nach einem Reload weg, ohne dass jemand hingesehen
hat.

### Testmaterial

`tests/fixtures/ocr/` enthält zwei echte `ocr_raw` als Regressionsbasis (der
schräge Lidl-Bon, der EDEKA-Bon mit Zwischensumme und Coupon). Der Netto-Bon
liegt bewusst nicht dabei: sein `ocr_raw` enthält eine Kontonummer vom
Zahlungsbeleg.

## LLM-Klassifizierung

`POST /api/aliases/classify` schickt Bezeichnungen ohne Wörterbucheintrag an
ein Sprachmodell und schreibt die Antworten als **Vorschläge**
(`origin='llm'`, `confirmed_at=NULL`). Ohne `ANTHROPIC_API_KEY` greift
`NoopClassifier` und der Endpunkt antwortet 503 — die App läuft ohne den
Dienst unverändert weiter, dieselbe Naht wie bei OCR.

**Es verlassen nur Bezeichnungen und der Händlername das Haus** — kein Bild,
kein Betrag, kein Zeitpunkt. Das ist der ganze Grund für diese Architektur
statt eines Vision-Modells pro Beleg.

Der Schritt braucht **keinen neuen Lesepfad**: er schreibt in `product_aliases`,
und die Prüfseite fragt die Tabelle ohnehin ab. Weil unbestätigte Einträge
nicht auflösen (siehe „Herkunft und Freigabe"), erscheint ein Vorschlag dort
als anklickbarer Chip, nicht als gesetzte Kategorie.

### Modellwahl und Kosten

`claude-haiku-4-5`, konfigurierbar über `CLASSIFY_MODEL`. Die Kostenfrage
entscheidet hier nichts: bei ~50 Namen pro Aufruf kostet die Klassifizierung
von 1000 Bezeichnungen rund **8 Cent** auf Haiku, 38 Cent auf Opus 5 — und ein
Haushalt produziert über die Lebensdauer der App ein paar hundert. Haiku ist
gewählt, weil kurze Textzuordnung sein Zuschnitt ist und ein Fehlgriff hier
billig bleibt: er landet als unbestätigter Vorschlag und kostet einen Klick.

Drei Entscheidungen im Adapter (`app/llm/claude.py`):

- **Ein Aufruf für viele Bezeichnungen** (`CLASSIFY_BATCH_SIZE`, Default 50).
  Der Systemprompt amortisiert sich über 50 Positionen statt über eine — das
  ist der Faktor, nicht die Modellwahl.
- **Structured Outputs** (`output_config.format`) statt Parsen. Die bekannten
  Kategorien stehen als `enum` im Schema und begrenzen die Ausgabe auf das
  bestehende Vokabular; das verhindert Beinahe-Duplikate wie „Käse" /
  „Käseprodukte". Neue Kategorien legt weiterhin ein Mensch an.
- **Kein Prompt-Caching.** Die Mindestlänge für einen cachebaren Prefix ist
  modellabhängig und bei Haiku 4.5 mit 4096 Token die höchste im Feld (Opus 5:
  512). Dieser Systemprompt ist ein Bruchteil davon — ein `cache_control` täte
  stillschweigend nichts (`cache_creation_input_tokens: 0`, kein Fehler) und
  kostete beim Wachsen nur den Schreibaufschlag.

Die Batch-API ist bewusst **nicht** benutzt: 50 % Rabatt auf einen zweistelligen
Cent-Betrag rechtfertigen kein Polling und keine `custom_id`-Zuordnung.

### Das Vokabular kommt von Menschen, nicht vom Modell

Zwei Regeln, die zusammengehören und beide aus dem ersten echten Durchlauf
stammen:

- `known_categories()` zählt **nur bestätigte** Einträge. Sonst setzt sich das
  Modell nach einem einzigen Lauf sein eigenes Vokabular und ist beim nächsten
  Mal darauf festgenagelt — gemessen: aus fünf Vorschlägen wurden fünf
  Kategorien, darunter ein falsches „Marmelade" für einen Joghurt, und keine
  davon hatte je ein Mensch abgesegnet.
- Unterhalb von `MIN_VOCABULARY` (5) fällt die `enum`-Beschränkung weg. Der
  Zweck des `enum` ist, Duplikate zu *bestehenden* Kategorien zu verhindern;
  solange kaum etwas dasteht, gibt es nichts zu duplizieren und die
  Beschränkung kostet alles: bei einer einzigen bekannten Kategorie bleibt dem
  Modell für jede Bezeichnung, die nicht zufällig hineinpasst, nur `null`.
  Genau so ging der erste Durchlauf aus — Wörterbuch „Käse", Bon mit Ingwer,
  null Treffer, ein bezahlter Aufruf für nichts.

Die Schleife schließt sich damit: das Modell schlägt vor, der Mensch bestätigt,
und **das Bestätigte** wird zum Vokabular für den nächsten Lauf.

### Was übersprungen wird

Jede Bezeichnung, zu der es **irgendeinen** Eintrag gibt — auch einen
unbestätigten. Ein zweiter Durchlauf über dieselben Belege kostet damit nichts,
und ein bereits abgelehnter Vorschlag wird nicht stur neu erzeugt. Wer neu
klassifizieren will, löscht den Eintrag.

Der Händlername geht als Hinweis mit, der Eintrag wird aber **global**
geschrieben (`merchant = NULL`) — dieselbe Regel, nach der die Prüfseite
bestätigte Einträge anlegt. Schriebe der Klassifizierer händlerspezifisch,
hinterließe jeder bestätigte Vorschlag eine Karteileiche: das Modell legt
`(Lidl, X)` an, der Mensch bestätigt `(NULL, X)`, und die erste Zeile bliebe
unbestätigt für immer stehen.

Zugeordnet wird über den **normalisierten Namen, nicht über die Position** in
der Antwort: ein Modell, das eine Zeile verschluckt, würde sonst alle folgenden
Kategorien um eins verschieben, und das fiele nirgends auf.

Ein `null` vom Modell ist eine gültige Antwort und kein Fehler — eine erfundene
Kategorie kostet mehr als eine fehlende, weil sie als Vorschlag weggeklickt
werden muss.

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

## Buchungsliste

> **Sprachregelung:** die Oberfläche nennt die Bestandteile einer Buchung
> **Elemente** („5 Elemente", „Element hinzufügen"). Code und Doku sagen
> weiterhin *Position* — `line_items`, `ParsedLine`, `position`,
> `_collect_lines`. Dieselbe Trennung wie bei `category`/„Warengruppe": der
> Code ist englisch bzw. fachlich, die Labels sind deutsch. „Elemente" wurde
> gewählt, weil ein Bon eben nicht nur Artikel enthält — Pfand, Rabatt, Coupon
> und Leergut sind genauso Zeilen, und jeder engere Begriff wäre bei der Hälfte
> davon gelogen.
>
> Der Zähler wird gebeugt (`1 Element`, `5 Elemente`). Klingt nach einer
> Kleinigkeit, ist aber der Fehler, den man beim Bauen zuverlässig übersieht —
> deshalb hängt ein Test daran.

`/` zeigt die Kategorie als eigene Spalte. Zeilen **mit** Positionen sind
anklickbar und öffnen ein `<dialog>` mit allen Positionen samt Warengruppe,
Menge, Einzelpreis und Summe; Zeilen ohne Positionen bleiben stumm — ein Klick, der ein
leeres Fenster öffnet, ärgert mehr als eine tote Zeile.

Der Inhalt des Fensters wird **serverseitig** gerendert und pro Buchung in ein
`<template>` gelegt, das JS beim Klick klont. Kein zweiter Lesepfad, kein Token:
`LineItem` hängt per `selectin` ohnehin an der Buchung, die Seite hat die Daten
also schon. Und Formatierung von Geld und Datum bleibt damit dort, wo sie laut
Konvention hingehört — im Template, nicht in JS.

Das native `<dialog>` bringt Fokusfalle, Escape und Backdrop mit. Ein
nachgebauter Overlay wäre mehr JS bei schlechterer Tastaturbedienung.

Die Fußzeile des Fensters zeigt `transactions.amount_cents`, nicht die Summe der
Zeilen darüber. Beide sind beim Buchen gleich — dafür sorgt die Summenklammer —
und der gespeicherte Betrag ist die Quelle, nicht eine nachgerechnete Zahl.

## Auswertung

`/auswertung` zeigt einen Monat oder ein Jahr: vier Kennzahlen, einen Ring
„wohin geht das Geld", zwölf Monatsbalken und zwei Ranglisten. Gerechnet wird
in `app/services/reporting.py`, acht Aggregate, keine Schleife über Buchungen.

**Die große Zahl in der Mitte ist kein Kontostand.** Sie ist die Summe aller je
erfassten Buchungen. Einen Kontostand kann diese App nicht kennen — es gibt
keine Bankanbindung, und es soll auch keine geben (siehe „Bewusst nicht
gebaut"). Wer einen will, bucht einmalig einen Anfangsbestand als ganz normale
Buchung (`source='manual'`); ab dann *ist* die Summe der Kontostand, solange
wirklich alles erfasst wird. Der Satz unter dem Ring sagt das ausdrücklich, und
er gehört dorthin: eine große Zahl ohne Beschriftung wird als Kontostand
gelesen, egal was man gemeint hat.

Der Ring zeigt eine Periode, die Mitte einen Bestand. Zwei verschiedene Dinge in
einem Bild sind vertretbar — unbeschriftet wären sie eine Falle.

### Ausgaben sind hier positiv

In der DB ist eine Ausgabe negativ. Diese Seite beantwortet „wohin geht das
Geld", und ein Ring aus lauter Minuszeichen ist nur Lärm. Gedreht wird genau
einmal, in den Aggregaten. Ein Wert, der danach *trotzdem* negativ ist, bedeutet
etwas: die Warengruppe hat unterm Strich Geld zurückgebracht (Pfand, Coupon).

### Monatsgrenzen sind menschlich

`REPORT_TZ = Europe/Berlin`. Eine Buchung vom 1. März 00:30 Berliner Zeit steht
als 28. Februar 23:30 in der DB und gehört trotzdem in den März. Die
Periodengrenzen werden lokal gebildet und erst dann nach UTC gedreht; die
Monatsbalken gruppieren über `booked_at AT TIME ZONE 'Europe/Berlin'`. Die
Sommerzeit fällt nie auf einen Monatsersten, deshalb ist der Aufbau eindeutig.

### Eine Währung, nicht alle addiert

`amount_cents` über verschiedene `currency`-Werte zu summieren ergibt eine Zahl
ohne Bedeutung. Leitwährung ist die mit den **meisten Buchungen** (nicht der
größten Summe — eine einzelne Urlaubsrechnung soll die Seite nicht übernehmen),
alles andere steht als Hinweis daneben.

### Kategorie im Ring, Warengruppe im Fenster

Dieselben zwei Ebenen wie überall, hier zum ersten Mal übereinander. Der Ring
läuft über `transactions.category` — das deckt *jede* Buchung ab, und die
Ringsumme ist damit die Ausgabe der Periode. Über `line_items.category` wäre er
feiner und **still unvollständig**: Positionen sind freiwillig, eine Handeingabe
ohne Elemente fehlte dann, ohne dass es auffällt.

Der Klick auf ein Segment öffnet die Warengruppen darin. Diese Aufschlüsselung
geht **immer** auf die Segmentsumme auf, notfalls über drei Resteimer: „ohne
Warengruppe" (Position ohne Wörterbucheintrag), „ohne Elemente" (Buchung ohne
Positionen) und „nicht zugeordnet" (Position ohne Betrag). Eine Liste, die
weniger zeigt als der Ring behauptet, lässt genau die Lücke offen, die man auf
einer Auswertungsseite sucht.

### Warum der Ring einfarbig verläuft

Nicht Geschmack, gemessen. Gegen die Flächen dieser App bestehen von einer
kategorialen Acht-Farben-Palette nur **vier Farben gleichzeitig** die Prüfung
auf Farbfehlsichtigkeit — jede fünfte Farbe fällt in mindestens einem der beiden
Modi durch (Normalsicht-ΔE 7,8–13,2 gegen die Schwelle 15). Vier Segmente sind
für diese Seite zu wenig.

Deshalb eine **Ordinal-Rampe in einem Farbton**, kräftig → hell mit fallendem
Anteil, plus ein neutrales Grau für „Sonstiges". Die Rampe behauptet damit gar
keine Identität — die tragen die Namen in der Legende daneben. Das ist auch der
Grund, warum ein Umsortieren der Kategorien von Monat zu Monat hier kein Problem
ist: eine Farbe, die nie „Lebensmittel" bedeutet hat, kann auch nichts Falsches
mehr bedeuten.

Fünf farbige Segmente, alles Weitere wird zu „Sonstiges" gebündelt. Ab etwa
sieben Farbklassen verschwimmen benachbarte, und zwanzig Segmente sind Konfetti.

Die Prozentanteile summieren sich auf **exakt 100,0 %** — der letzte trägt die
Rundungsdifferenz. Steht unter einer Legende erst einmal „99,7 %", glaubt
niemand mehr der Tabelle.

### Kein zweiter Lesepfad

Alles wird serverseitig gerendert, das Drilldown-Fenster wie in der
Buchungsliste als `<template>` pro Segment. Kein Token, kein `fetch`, und die
Formatierung von Geld bleibt im Template. Jede Grafik hat ihren Tabellenzwilling
unter „Zahlen als Tabelle" — die Fassung, die ohne Farbe, ohne Maus und im
Ausdruck funktioniert.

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
