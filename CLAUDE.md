# CLAUDE.md — Finanz-App

Selbstgehostete Finanz-/Ausgaben-App. Läuft in einem Debian-LXC auf Proxmox,
Zugriff ausschließlich über Tailscale. Kein öffentlicher Reverse Proxy.

## Überblick

Eine FastAPI-Anwendung mit Postgres-Backend, die manuelle Ausgaben erfasst und
Belegbilder entgegennimmt. Die OCR-Verarbeitung läuft als **eigener Container**
(`ocr/`) und wird über `OCR_URL` angesprochen; die App selbst enthält keine
Bildverarbeitung. Ist `OCR_URL` leer, greift `NoopOCR` und Uploads landen auf
`skipped` — die Anwendung läuft dann vollständig ohne den Dienst weiter.

**Mehrbenutzer, aber getrennt.** Jeder Benutzer sieht ausschließlich seine
eigenen Buchungen und Belege; geteilt wird nur, was ausdrücklich geteilt wird
(„Geteilte Kosten") und das Wörterbuch. Anmeldung über eine Sitzung im Browser,
über einen persönlichen Bearer-Token für alles ohne Browser — Details unter
„Auth".

**Wer teilt, teilt die Zahl.** Eine geteilte Ausgabe zählt bei beiden Seiten
mit dem jeweiligen Anteil — in der Buchungsliste und in der Auswertung. Die
Buchung selbst bleibt unverändert bei dem, der sie erfasst hat; ausgerechnet
wird die Sicht darauf in `app/services/ledger.py`. Geteilt werden kann die
ganze Buchung oder einzelne Elemente.

**Abos buchen von selbst.** Als einzige Stelle in dieser App — sonst kommt
nichts ohne einen Menschen in die Zahlen. Das Gegengewicht ist ein rückwirkend
setzbares Enddatum, das die zu viel erzeugten Buchungen wieder wegräumt.
Einen Scheduler gibt es dafür nicht: der Nachhol-Lauf hängt am Seitenaufruf,
und die Fälligkeiten sind abgeleitet statt gespeichert. Details unter „Abos".

Die Oberfläche gibt es auf **Deutsch, Englisch und Spanisch**; die Sprache hängt
am Konto, nicht am Browser. Was ein Mensch eingetippt hat — Kategorien,
Warengruppen, Zahlarten — bleibt dabei stehen, wie es eingetippt wurde. Details
unter „Sprachen".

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
- **Gelesen wird in der Zone des Kontos** (`users.timezone`, Migration 0011).
  Das ändert nichts an der Speicherung und alles an der Einordnung — Details
  unter „Zeitzone".

### `source` / `external_id`

Jede Buchung trägt eine Herkunft. Das ist das Muster, an dem später
Bankanbindung, PayPal etc. andocken, ohne das Schema zu ändern.

- `source` ist ein freies Textfeld, aber praktisch eine Enum:
  `manual` (Handeingabe / API), `receipt` (auf der Prüfseite aus einem
  Belegbild gebucht), `subscription` (von einem Abo erzeugt), später z. B.
  `dkb`, `paypal`.
- `external_id` ist die ID **im Quellsystem**. Bei `manual` wird dort der
  `Idempotency-Key` abgelegt, bei `receipt` der `sha256` des Belegbildes, bei
  `subscription` `<abo_id>:<fälligkeitsdatum>`.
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
users ──1:n──> user_sessions
  │
  ├──1:n──> transactions ──1:n──> line_items <───┐
  │              ^   │                           │
  │              │   └──0:n──── expense_shares   │
  │              │                    │  │       │
  │              │                    │  └─1:n─> expense_share_items
  │              │                    └──> users (counterpart)
  │              │
  ├──1:n──> attachments   (transaction_id ist NULLABLE:
  │                        ein Beleg kann vor der Buchung da sein)
  │
  ├──1:n──> user_categories (der Startbestand der Kategorien-datalist,
  │                          bewusst **ohne** Beziehung zu transactions:
  │                          die Buchung kopiert den Namen — siehe
  │                          „Kategorie (Buchungsebene)")
  │
  └──1:n──> subscriptions  (bewusst **ohne** Beziehung zu transactions:
                            die Verbindung ist source='subscription' plus
                            external_id='<abo_id>:<datum>' — siehe „Abos")

product_aliases              (bewusst ohne Beziehung zu line_items **und**
                              ohne user_id — geteiltes Nachschlagewerk)
```

`transactions.user_id` und `attachments.user_id` sind **NOT NULL**. Das ist die
Datentrennung, und sie hängt an der Query, nicht an der Oberfläche: jede
Abfrage filtert darauf. Eine vergessene `WHERE user_id`-Klausel sieht in keiner
Antwort falsch aus, solange man mit einem Konto testet — deshalb prüft
`tests/test_trennung.py` jeden Pfad gegen **zwei** Benutzer.

`expense_share_items` ist die einzige Stelle, an der ein Anteil auf einzelne
`line_items` zeigt — und zwar auf die des **Besitzers**. Der Gegenpart bekommt
darüber Lesezugriff auf genau diese Zeilen und auf keine andere; die Zeile in
*seiner* Buchungsliste entsteht daraus und existiert nirgends als eigener
Datensatz. Details unter „Geteilte Kosten".

**Das Wörterbuch ist bewusst geteilt.** `product_aliases` hat keine `user_id`:
es ist ein Nachschlagewerk und wird umso besser, je mehr Belege hineinlaufen.
Was darin steht, ist ohnehin keine Buchungsinformation, sondern die Antwort auf
„was ist `BADEJUNGE SCH.`".

Die beiden Dedup-Klammern tragen den Benutzer mit:
`UNIQUE (user_id, source, external_id)` und `UNIQUE (user_id, sha256)`. Zwei
Personen im Haushalt fotografieren denselben Bon; global unique hieße, die
zweite bekäme mit 200 die Buchung der ersten zurück — ein Datenleck, das wie
Idempotenz aussieht.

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

`transactions.category` ist Freitext mit `datalist`, und **das Vokabular gehört
einem Benutzer**. Es hat seit Migration 0010 zwei Quellen, beide auf denselben
Menschen gefiltert: seinen Startbestand in `user_categories` und alles, was er
selbst schon vergeben hat. Wer etwas Neues tippt, hat es damit angelegt — die
zweite Quelle zieht das von allein nach.

Bis August 2026 stand dort `BASE_CATEGORIES` aus dem Code plus alles, was
**irgendwer** auf diesem Host vergeben hatte. Beides war falsch:

- Die Liste über alle Konten war eine vergessene `WHERE user_id`-Klausel. Kein
  Betrag und kein Händler standen darin, aber sehr wohl die Auskunft, welche
  Fächer die anderen führen — dieselbe Sorte Fehler, die `tests/test_trennung.py`
  sonst überall abfängt und die mit einem einzigen Testkonto in keiner Antwort
  falsch aussieht.
- Eine **deutsche** Startliste ist auf einer spanischen Oberfläche eine
  Einladung, dasselbe Fach ein zweites Mal unter anderem Namen anzulegen.
  Kategorien werden nicht übersetzt (siehe „Sprachen") — also darf die App auch
  keine vorgeben, die eine Sprache behauptet, die der Benutzer nicht spricht.

Migration 0010 hat die bestehenden Konten einmalig geseedet: neun
Standardkategorien plus alles, was sie schon vergeben hatten. **Neue Konten
fangen leer an.** `BASE_CATEGORIES` steht weiter im Code, ist aber ab da
Geschichte und kein Vokabular mehr — wer die Konstante erweitert, erweitert
nichts.

**Eine Kategorienverwaltung ist das trotzdem nicht** (siehe „Bewusst nicht
gebaut"). Es gibt keine Oberfläche dafür, keinen Endpunkt und keinen Weg,
einen Eintrag umzubenennen. Die Tabelle ist ausschließlich der Startbestand;
der Unterschied zu vorher ist nur, dass der Anfang jetzt jemandem gehört.

`MERCHANT_CATEGORIES` schlägt aus dem Händlernamen vor. Das ist ein
**Vorschlag** im selben Rang wie das gedruckte Minus beim Gutschrift-Häkchen:
er landet ausschließlich in einem *leeren* Feld, und wer selbst etwas eingetragen
hat, behält es.

Vorgeschlagen wird aber nur, was der Benutzer **schon führt**
(`merchant_categories_for()`). Ungefiltert trüge „Lidl" die Kategorie
`Lebensmittel` in ein spanisches Konto, und zwar nicht als Anzeige, sondern als
Wert in der Datenbank, wo er bleibt. Die Beschränkung hebt sich von selbst auf:
ein leeres Konto bekommt keine Vorschläge, und mit jedem getippten Fach
schalten sich die passenden Händler frei.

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

Nachträglich änderbar ist die Kategorie seit August 2026 — über den
Bearbeiten-Dialog der Buchungsliste, siehe „Buchungen ändern und löschen". Am
Vokabular ändert das nichts: es bleibt Freitext mit `datalist`, und eine
Kategorienverwaltung entsteht daraus nicht.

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

Nur die `RECEIPT_KEEP_COUNT` (Default 10) neuesten Belegbilder **je Benutzer**
bleiben auf der Platte. Der Cleanup läuft als BackgroundTask nach jedem Upload,
und zwar nur über die Belege dessen, der hochgeladen hat — sonst räumte reger
Betrieb des einen die Belege des anderen weg.

Deshalb steht der Benutzer auch **im Ablagepfad**
(`<DATA_DIR>/receipts/<user_id>/YYYY/MM/<sha256>.<ext>`). Ohne ihn zeigten zwei
Zeilen auf dieselbe Datei, und die Retention der einen löschte das Bild der
anderen.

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

**Zwei Ausweise für denselben Benutzer**, beide enden in `app/api/deps.py` bei
einem `User`-Objekt:

| | **Session-Cookie** | **Bearer-Token** |
| ---------- | ---------------------------- | ------------------------------ |
| Für        | den Browser                  | iPhone-Shortcuts, `curl`, Skripte |
| Woher      | `POST /api/auth/login`       | `users.api_token`, fest        |
| Speicher   | `user_sessions`, nur sha256  | Klartext in der Zeile          |
| Widerrufbar| ja, einzeln oder alle        | nur durch Erneuern             |

Offen sind nur `/health` und `/login`. Alles unter `/api` hängt an
`current_user` (Router-Dependency, damit eine neue Route nicht versehentlich
ungeschützt hinzukommt); Anmelden und Abmelden stehen an einem **eigenen**
Router daneben statt als Ausnahmeliste in der Prüfung — eine Ausnahmeliste
wächst mit der Zeit.

Alle HTML-Seiten brauchen eine Sitzung. Sie antworten ohne sie **nicht** mit
401, sondern mit 303 auf `/login?next=…`: eine 401 ist im Browser eine leere
weiße Seite. `?next=` nimmt nur seiteninterne Ziele an (`_safe_next`) — sonst
wäre die Anmeldeseite eine offene Weiterleitung.

Drei Dinge, die nicht offensichtlich sind:

- **Ein gesetzter, aber falscher Bearer-Token fällt nicht aufs Cookie zurück.**
  Sonst liefe ein kaputter Shortcut weiter, solange man nebenbei im selben
  Browser angemeldet ist, und fiele erst auf, wenn man es nicht ist.
- **Passwörter über `hashlib.scrypt`** aus der Stdlib, Format
  `scrypt$n$r$p$salt$hash`. Kein argon2/bcrypt — nicht aus Prinzip, sondern
  weil auf diesem Host die Platte der Engpass ist. Der unbenutzbare Hash `!`
  heißt „Konto existiert, Anmeldung noch nicht eingerichtet".
- **Der API-Token liegt im Klartext in der DB**, weil er unter
  `/einstellungen` einsehbar sein muss — ein Hash könnte das nicht leisten.
  Gesucht wird trotzdem timing-safe: indiziert über `api_token_prefix` (die
  ersten 8 Zeichen), verglichen mit `compare_digest` über den ganzen Wert.
  Wer `TOKEN_PREFIX_LEN` ändert, sperrt alle bestehenden Token aus.

Das Cookie ist `HttpOnly` und `SameSite=Lax`; **kein** `Secure`, weil Tailscale
hier ohne TLS läuft und der Browser das Cookie über http sonst gar nicht erst
speichert. `SameSite=Lax` ist zugleich der CSRF-Schutz: fremde Seiten können
damit keine verändernde Anfrage auslösen.

Die HTML-Seiten bleiben **Clients der eigenen API**, kein zweiter Schreibweg.
Geändert hat sich nur der Ausweis: kein Token mehr im `localStorage`, das
Cookie geht von selbst mit. Wer hier ein serverseitiges Formular-POST ergänzt,
umgeht diese Naht. Der Server backt den Token nirgends ins HTML — auch nicht
in den Einstellungen, die ihn anzeigen: die holen ihn per `fetch` von
`/api/me`, sobald jemand danach fragt (ein Test hängt daran).

### Die Einstellungen sind ein Fenster

Der Klick auf den eigenen Namen in der Navigation öffnet ein `<dialog>` **über
der aktuellen Seite**, statt sie zu verlassen. Wer die Sprache umstellt, die
Zeitzone wechselt oder seine Benutzer-ID vorliest, verliert damit nicht seinen
Platz in der Buchungsliste.

Vier Dinge lassen sich dort einstellen: **Sprache**, **Zeitzone**, Passwort und
API-Token. Die ersten beiden hängen am Konto und nicht am Browser — dieselbe
Person soll auf jedem Gerät dasselbe sehen. Gespeichert wird über die API wie
alles hier; nach dem Erfolg lädt die Seite neu, statt die Beschriftungen im DOM
zu tauschen. Bei der Zeitzone erst recht: sie steckt in jedem gerenderten
Zeitstempel *und* in den Zahlen der Auswertung, und sie in JS nachzuziehen
hieße, die Umrechnung ein zweites Mal zu haben.

`/einstellungen` bleibt trotzdem als Seite bestehen — als Lesezeichenziel, als
Ziel des Links und als Fassung ohne JavaScript. Beide Wege rendern **dasselbe
Teilstück** (`_einstellungen.html`) mit demselben Kontext; das Fenster holt es
sich beim Öffnen von `/einstellungen/inhalt`, also von einem Handler, der nur
das Seitengerüst weglässt. Kein zweiter Lesepfad: die Alternative wäre gewesen,
die Einstellungen in JS aus JSON zusammenzusetzen, und damit hätte jede
Beschriftung dieser Seite eine zweite Fassung bekommen.

Drei Dinge, die daran hängen:

- **Nachgeladen, nicht mitgeliefert.** Das Fenster ist beim Ausliefern leer.
  Sonst kostete die Sitzungsliste eine zusätzliche Abfrage auf *jeder* Seite,
  und eine Liste offener Geräte, die seit dem Seitenaufbau veraltet, ist genau
  die Auskunft, die man nicht veraltet haben will. Beim Schließen wird der
  Inhalt verworfen — ein aufgedeckter Token soll beim nächsten Öffnen wieder
  verdeckt sein.
- **Keine `id` im Teilstück, nur `data-el` / `data-act`.** Das Markup landet
  mitten in fremden Seiten, und `#msg` gibt es auf `/geteilt` bereits; ein
  `getElementById("msg")` hätte dort die Meldungsbox jener Seite erwischt.
  `App.bindSettings(root)` sucht deshalb alles **relativ zur Wurzel**.
- **Das Verhalten steht in `base.html`**, nicht im Teilstück. Ein `<script>`
  in nachgeladenem HTML wird beim Einhängen nicht ausgeführt — die Seite hätte
  funktioniert und das Fenster wäre tot gewesen.

**Belege liegen zusätzlich hinter dem Eigentümer.** Ein fremder Beleg ist 404,
nicht 403 — eine 403 bestätigte, dass es ihn gibt, und ein Bon zeigt Uhrzeit,
Filiale und die letzten Kartenziffern. Dieselbe Regel bei fremden Buchungen.

### Benutzer anlegen

Nur auf der Kommandozeile (`app/users.py`):

```bash
docker compose exec api python -m app.users add lucas
docker compose exec api python -m app.users add maria --language es
docker compose exec api python -m app.users list
docker compose exec api python -m app.users passwd lucas
docker compose exec api python -m app.users token lucas --rotate
```

Eine Registrierungsseite gibt es bewusst nicht: bei `BIND_ADDR=0.0.0.0` hängt
die App am ganzen LAN, und ein offenes Anmeldeformular wäre dort ein offenes
Anmeldeformular fürs LAN. Passwörter nimmt die CLI nie als Argument entgegen —
alles in der Kommandozeile landet in der Shell-Historie und in `ps`.

### Die kurze Benutzer-ID

`users.public_id`, fünf Zeichen aus `23456789ABCDEFGHJKMNPQRSTUVWXYZ` — ohne
`0/O` und ohne `1/I/L`, weil die ID vorgelesen und abgetippt wird. Sie ist
**kein Geheimnis** und steht im Klartext auf der Einstellungsseite; sie ist die
Adresse zum Teilen.

Beim Eintippen werden nur Groß-/Kleinschreibung, Leer- und Bindestriche
geglättet. Bewusst **keine** Faltung von Verwechslungen (`O`→`0`): das Alphabet
enthält von jedem dieser Paare gar kein Zeichen, es gäbe also kein Ziel.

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

`/buchungen` zeigt die Kategorie als eigene Spalte. Zeilen **mit** Positionen
sind anklickbar und öffnen ein `<dialog>` mit allen Positionen samt Warengruppe,
Menge, Einzelpreis und Summe; Zeilen ohne Positionen bleiben stumm — ein Klick,
der ein leeres Fenster öffnet, ärgert mehr als eine tote Zeile.

**In der Liste stehen zwei Sorten Zeilen**, und sie kommen fertig gerechnet aus
`ledger.recent_rows()`:

- **eigene Buchungen**, mit dem Betrag, der nach dem Teilen auf einen selbst
  entfällt. Ist geteilt worden, steht der volle Betrag klein darunter — sonst
  fragt man sich bei jeder Zeile, wo der Rest geblieben ist.
- **übernommene Anteile** an fremden Buchungen, markiert mit „von <Name>".
  Zahlart und Notiz fehlen dort, das Belegbild ohnehin; anklickbar sind sie,
  wenn Elemente geteilt wurden, und zeigen dann genau diese.

Der Inhalt des Fensters wird **serverseitig** gerendert und pro Zeile in ein
`<template>` gelegt, das JS beim Klick klont. Kein zweiter Lesepfad, kein Token:
`LineItem` hängt per `selectin` ohnehin an der Buchung, die Seite hat die Daten
also schon. Und Formatierung von Geld und Datum bleibt damit dort, wo sie laut
Konvention hingehört — im Template, nicht in JS. Dasselbe gilt für die
Elementauswahl im Teilen-Dialog: die Häkchenliste steht als `<template>` pro
Buchung im Markup, JS klont sie und rechnet nur mit `data-total` weiter.

Das native `<dialog>` bringt Fokusfalle, Escape und Backdrop mit. Ein
nachgebauter Overlay wäre mehr JS bei schlechterer Tastaturbedienung.

Die Fußzeile des Fensters zeigt `transactions.amount_cents`, nicht die Summe der
Zeilen darüber. Beide sind beim Buchen gleich — dafür sorgt die Summenklammer —
und der gespeicherte Betrag ist die Quelle, nicht eine nachgerechnete Zahl.
Ist geteilt worden, kommt daneben eine zweite Spalte „Mein Anteil"; sie steht
**nur** dann da, sonst wäre es eine Spalte mit denselben Zahlen.

## Buchungen ändern und löschen

Seit August 2026 lässt sich eine Buchung korrigieren und entfernen — über den
Knopf „bearbeiten" an jeder eigenen Zeile, `PATCH` und `DELETE` auf
`/api/expenses/{id}`. Das Löschen sitzt im selben Fenster, unter einer
Trennlinie und hinter einer Vorschau.

**Das widerspricht dem „abgeschlossenen Datensatz" nicht.** Was dieser Satz an
drei Stellen schützt — `line_items.category` kopiert statt verweist,
`expense_shares.amount_cents` speichert die Zahl statt der Regel, eine
Abo-Änderung lässt erzeugte Buchungen stehen —, ist immer dasselbe: die
Änderung als **Nebenwirkung** von etwas anderem. Ein Mensch, der seinen eigenen
Tippfehler korrigiert, ist die bewusste Aktion, die im Wörterbuch-Kapitel
ausdrücklich offengelassen ist. Das frühere Hindernis („wie kommt die offene
Startseite an einen Token") ist mit der Anmeldung weggefallen.

### Was geändert werden darf

| | änderbar | Bremse |
| ----------------------- | ---------- | ---------------------------------- |
| Datum, Händler, Kategorie, Zahlart, Notiz | immer | ausgeglichener Anteil |
| Betrag, Währung         | nur an einer **einfachen** Buchung | Anteil oder Elemente |
| Elemente                | gar nicht  | — |
| Eigentümer, Herkunft, Status | gar nicht | stehen nicht im Schema |

Vier Bremsen, alle in `app/services/expenses.py` und alle mit Test:

1. **Ein ausgeglichener Anteil sperrt alles** (`settled_at`). Dort ist echtes
   Geld geflossen — dieselbe Grenze, die `subscriptions._block_reason` zieht.
2. **Ein offener Anteil sperrt Betrag und Währung.** Der Anteil ist bewusst
   eine gespeicherte Zahl und keine abgeleitete (siehe „Der Betrag wird
   gespeichert, nicht die Regel"); er wanderte also nicht mit, und die Zeile
   zeigte zwei Zahlen, von denen keine erkennbar die gemeinte ist. Wer
   korrigieren muss, nimmt die Teilung zurück und teilt neu.
3. **Elemente sperren Betrag und Währung.** Es gibt keinen Änderungsweg für
   `line_items`, und die Summenklammer `sum(line_items) == amount_cents` bliebe
   sonst bei jeder Betragskorrektur zurück. Eine Buchung mit Elementen ist ein
   geprüfter Beleg; ihn umzuschreiben ist Sache der Prüfseite.
4. **Eine Abo-Buchung ist nicht löschbar.** Das ist die unauffälligste und
   deshalb die wichtigste: offene Fälligkeiten sind die Differenz aus
   `due_dates()` und den vorhandenen `external_id`-Werten, eine gelöschte Zeile
   ist damit wieder *offen* und wird beim nächsten Seitenaufruf neu gebucht.
   Löschen wäre schlicht wirkungslos. Der Weg dafür ist `ends_on` am Abo, und
   nur der räumt auch die Regel dahinter weg.

Der **Eigentümer** steht deshalb nicht in `ExpenseUpdate`:
`expense_shares.owner_id` spiegelt ihn, und die Salden laufen über diese Spalte
statt über einen Join. Ein Änderungsweg, der ihn verschöbe, ließe beide
auseinanderlaufen — der Kommentar am Modell sagt das an Ort und Stelle.

`ExpenseUpdate` liest `model_fields_set`: **nicht mitgeschickt heißt
unverändert.** Kategorie und Notiz lassen sich ausdrücklich auf `null` setzen,
also leeren; Händler, Zahlart, Datum, Betrag und Währung nicht — ein Validator
weist `null` dort ab. Ohne diese Unterscheidung wäre „Feld weggelassen" von
„Feld auf null" nicht zu trennen, und eine Korrektur an der Notiz löschte den
Händler mit.

### Löschen zeigt vorher, was verschwindet

`POST /api/expenses/{id}/delete/preview` ändert nichts und zählt auf: Elemente,
Gegenparts, Belege. Dieselbe Bauart wie `POST …/end/preview` beim rückwirkenden
Kündigen — die Zahl steht vor dem Klick auf dem Schirm.

- **Elemente und Anteile gehen mit** (`delete-orphan`). Beim Gegenpart
  verschwindet die Zeile ersatzlos; das ist keine neue Eigenschaft, sondern
  genau das, was schon beim Zurücknehmen einer Teilung passiert — die Zeile
  drüben ist eine Ableitung, kein zweiter Datensatz.
- **Der Beleg geht nicht mit.** `attachments.transaction_id` ist
  `ON DELETE SET NULL`, `ocr_raw` und `sha256` sind dauerhaft. Er kehrt als
  ungebucht nach `/pruefen` zurück, und sein Status geht dabei auf
  `needs_review` zurück. Das ist kein Schönheitsschritt: löschbar ist in der
  Retention ausschließlich `done`, und ohne den Rückschritt wäre der Beleg
  ungebucht und trotzdem zum Wegräumen freigegeben — womöglich weg, bevor
  jemand ihn erneut prüfen kann. Die Vorschau sagt außerdem, bei wie vielen das
  Bild schon geräumt ist.

### Die Sperren kommen vom Server

`LedgerRow.edit_block` / `.amount_block` / `.delete_block` reichen sie fertig
ins Markup, als `data-`Attribute am Knopf. Der Dialog stellt sie nur dar. Eine
zweite Fassung der Regeln in JS wäre derselbe Driftfall, gegen den hier schon
`normalize()` und die Vorverarbeitung abgesichert sind — und die Fassung, die
zählt, sitzt ohnehin am Endpunkt: was durchrutscht, fängt die 409 ab.

Zwei Kleinigkeiten, die daran hängen:

- **Der Knopf steht an jeder eigenen Zeile, auch an einer gesperrten.** Der
  Dialog sagt dann, *warum* ein Feld feststeht. Ein fehlender Knopf sagt gar
  nichts, und die häufigste Frage wäre „warum kann ich das hier nicht ändern".
- **Das Datumsfeld zeigt Ortszeit** und schreibt die Zone daneben. Bis August
  2026 stand dort UTC, und das war damals richtig — die Liste zeigte auch UTC.
  Seit die Zone am Konto hängt (siehe „Zeitzone"), wäre es der einzige Ort in
  der App mit einer anderen Zeit als überall sonst. Die Zone steht trotzdem
  dabei, weil dieses Feld einen *gespeicherten* Wert korrigiert; `/neu` braucht
  das nicht, dort tippt jemand ein, wann etwas war.

Nicht gebaut und bewusst offen: **eine Historie und ein Papierkorb.** Beides
wäre ein dritter Zustand zwischen „Buchung" und „weg" — dasselbe Muster, das
beim Zeilenparser und beim `localStorage`-Entwurf schon abgelehnt ist.

## Geteilte Kosten

Eine Buchung mit jemandem teilen, ohne dass sie ihm gehört. `/geteilt` zeigt
die Salden und die offenen Posten, geteilt wird über den Knopf in der
Buchungsliste — wahlweise die ganze Buchung oder einzelne **Elemente**.

**Die Buchung bleibt beim Ersteller. Die Zahl wird geteilt.** Das Teilen legt
*daneben* einen Schuldposten an (`expense_shares`) und fasst die Buchung selbst
nicht an: sie ist ein abgeschlossener Datensatz, ihr Betrag ist der, der auf
dem Bon stand, und eine spätere Abmachung darf ihn nicht rückwirkend
umschreiben — derselbe Grund wie bei `line_items.category`.

Was sich aus dem Schuldposten ergibt, ist eine **Sicht**, und die rechnet
`app/services/ledger.py` an genau einer Stelle aus:

- Wer 20,00 € auslegt und hälftig teilt, sieht die Buchung in seiner Liste und
  seiner Auswertung mit **10,00 €** — der volle Betrag steht als Kontext
  daneben.
- Der Gegenpart bekommt dieselben 10,00 € als eigene Zeile in *seiner*
  Buchungsliste und in *seiner* Auswertung.

Weil beide Seiten aus derselben gespeicherten Zahl entstehen, geht die Rechnung
im Haushalt auf: was der eine weniger zählt, zählt der andere mehr. Genau
deshalb sitzt die Umrechnung in einem Modul und nicht je einmal in der Liste
und in der Auswertung — zwei Fassungen davon wären zwei Haushaltsbudgets.

> **Das war einmal anders.** Bis August 2026 zählte eine geteilte Buchung beim
> Ersteller **voll**, und der Gegenpart sah sie nur unter „Geteilte Kosten".
> Die Begründung — eine Buchung ist abgeschlossen — gilt weiterhin und ist der
> Grund, warum auch heute nichts an der Zeile geändert wird. Was dazukam, ist
> die Trennung zwischen dem *Datensatz* und dem, was er für die Beteiligten
> bedeutet.

**Die Zeile beim Gegenpart ist eine Ableitung, keine zweite Buchung.** Es gibt
nach wie vor keinen Datensatz, der zwei Leuten gehört: sie hat keine eigene ID
in `transactions`, sie lässt sich nicht ändern, nicht weiterteilen und nicht
löschen, und wenn der Besitzer die Teilung zurücknimmt, ist sie ersatzlos weg.
Die Alternative wäre eine kopierte Buchung beim anderen gewesen — und damit
zwei Datensätze über denselben Einkauf, die ab dem ersten Tippfehler
auseinanderlaufen.

### Elemente statt der ganzen Buchung

Der Teilen-Dialog listet die Elemente der Buchung mit einem Häkchen je Zeile,
alle vorausgewählt. Wer nichts anfasst, teilt wie bisher die ganze Buchung; wer
abwählt, teilt den Rest nicht mit. Der Modus (50/50, voll, umgekehrt) rechnet
dann über die **Summe der ausgewählten Elemente**.

Gespeichert wird das in `expense_share_items` — eine Zeile je geteiltem Element
mit ihrem Cent-Betrag. Zwei Eigenschaften hängen daran:

- **`sum(items) == share.amount_cents`, immer.** Verteilt wird per
  Größte-Reste-Verfahren (`shares.distribute()`), damit beim Aufteilen kein
  Cent verlorengeht. Ein Anteil, der nicht auf seine Aufschlüsselung aufgeht,
  produziert in der Auswertung eine Lücke, die niemand mehr zuordnen kann.
- **Verteilt wird auch, wenn die ganze Buchung gemeint war.** Sonst fehlte den
  Warengruppen im Detailfenster genau der abgegebene Betrag, während die
  Kategorie darüber ihn schon abgezogen hat — die Aufschlüsselung ginge nicht
  mehr auf die Segmentsumme auf (siehe „Kategorie im Ring, Warengruppe im
  Fenster").

**Der Gegenpart sieht nur die geteilten Elemente.** Drei von acht heißt drei;
die anderen fünf sind der Einkauf des Besitzers. Dieselbe Zurückhaltung wie
beim Belegbild, das ohnehin beim Eigentümer bleibt.

Ein Anteil bezieht sich auf höchstens eine Teilmenge, weil
`UNIQUE (transaction_id, counterpart_id)` steht: dieselbe Buchung ein zweites
Mal mit **derselben** Person zu teilen bleibt eine 409. Mit einer *anderen*
Person geht es — das ist der Fall, für den die Elementauswahl da ist, und
deshalb bleibt der „teilen"-Knopf auch an einer bereits geteilten Zeile stehen.

### Der Betrag wird gespeichert, nicht die Regel

`amount_cents` ist vorzeichenbehaftet **aus Sicht des Buchungsbesitzers**:
positiv heißt „der andere schuldet mir", negativ „ich schulde dem anderen".
Für den Gegenpart dreht `ExpenseShare.signed_for()` das Vorzeichen — an genau
einer Stelle, weil eine Drehung zu viel eine Forderung still in eine Schuld
verwandelt.

Die drei Knöpfe sind nur Rechenvorschriften für den Moment des Teilens:

| Knopf | `mode` | bei einer Ausgabe von 20,00 € |
| ----------------- | --------- | -------------------- |
| 50/50             | `even`    | +10,00 € |
| Voll erstatten    | `full`    | +20,00 € |
| Ich schulde       | `reverse` | −20,00 € |

`mode` wird nur für die Anzeige mitgeschrieben („50/50" statt „12,34 €").
Gerechnet wird kaufmännisch wie überall; bei ungeraden Cent trägt der Besitzer
den halben Cent mehr. Weil der Cent-Betrag gespeichert wird und nicht die
Regel, ist eine spätere Aufteilung 30/70 **reine Oberfläche** und braucht keine
Migration — `amount_cents` im Request überschreibt die Berechnung schon heute.

Würde der Saldo stattdessen bei jedem Aufruf aus der Buchung abgeleitet, änderte
eine Korrektur an der Buchung rückwirkend eine Schuld, die vielleicht längst
beglichen ist.

### Es gibt kein Benutzerverzeichnis

Geteilt wird über die **Benutzer-ID**, die man vom Gegenüber bekommen hat. Kein
Endpunkt listet oder durchsucht Benutzer, auch nicht mit gültiger Anmeldung.
Eine Auswahlliste aller Konten auf dem Host wäre bei einer selbstgehosteten App
für zwei bis drei Personen kein Komfort, sondern eine Auskunft darüber, wer
hier sonst noch ein Konto hat.

`GET /api/shares/counterparts` sieht nach einer Ausnahme aus und ist keine: es
liefert ausschließlich Personen, mit denen der Aufrufer **bereits geteilt hat**.
Die „Zuletzt"-Chips im Teilen-Dialog entstehen also erst durch Benutzung und
sind selbstbeschränkend.

### Wer was darf

- **Anlegen** darf nur, wem die Buchung gehört. Eine fremde Buchung ist 404.
- **Ausgleichen** dürfen beide. Wer bezahlt hat, weiß es zuerst; wer Geld
  bekommen hat, auch. Ein einseitiges Recht hieße, dass einer auf den anderen
  warten muss, um eine erledigte Zeile loszuwerden. `settled_by_id` hält fest,
  wer es war — sonst ist hinterher unklar, ob gezahlt oder verzichtet wurde.
- **Zurücknehmen** darf nur der Besitzer. Sonst löschte der Schuldner die
  Forderung gegen sich selbst weg.
- Rückgängig machen geht: ein Fehlklick wäre sonst nur über die DB zu beheben.

`UNIQUE (transaction_id, counterpart_id)` verhindert, dass dieselbe Buchung
zweimal mit derselben Person geteilt wird — das wäre keine Korrektur, sondern
eine stille Verdopplung der Schuld.

**Der Gegenpart sieht die Buchung, aber nicht das Belegbild.** Händler, Betrag,
Datum, Kategorie und die geteilten Elemente stehen im Posten;
`/api/receipts/{id}/image` bleibt beim Eigentümer. Ein Bon zeigt mehr, als für
eine Schuld nötig ist. **Die Zahlart geht ebenfalls nicht mit** — sie steht
nicht in dem, was ein Anteil aussagt, und mit welcher Karte jemand bezahlt hat,
geht den Schuldner nichts an.

### Salden

Ein SQL-Aggregat über beide Richtungen (`CASE` auf `owner_id`), gruppiert nach
Gegenpart **und Währung**. Verschiedene Währungen werden nicht addiert, aus
demselben Grund wie auf der Auswertungsseite. Beglichene Posten fallen aus dem
Saldo, bleiben aber in „Zuletzt geteilt": die Liste beantwortet „mit wem hatte
ich zu tun", nicht „wer schuldet mir".

**Ausgeglichen heißt nicht weg.** Ein beglichener Posten verschwindet aus dem
Saldo und bleibt im Ledger: bezahlt zu haben ändert nichts daran, dass die
Ausgabe stattgefunden hat. Fiele die Zeile mit dem Ausgleich aus der Liste,
schrumpfte der eigene Monat rückwirkend, sobald man das Geld überweist.

### Der Ledger

`app/services/ledger.py` ist die einzige Stelle, an der aus Buchungen und
Anteilen wird, was jemand tatsächlich zählt. Es gibt sie in zwei Fassungen,
weil zwei Seiten sie brauchen:

| | Fassung | Für |
| ---------------- | ------------------------------ | ------------------ |
| `transactions()` | `UNION ALL`-Subquery über Buchungszeilen | die elf Aggregate der Auswertung |
| `items()`        | dieselbe Idee für Elemente     | Warengruppen im Detailfenster |
| `recent_rows()`  | fertige Zeilen als Objekte     | `/buchungen` |

Die SQL-Fassungen stehen dort, wo früher `Transaction` bzw. `LineItem` stand.
Damit steckt der **Eigentümerfilter im Ledger** und nicht mehr in
`reporting._in_period()` — er kann in einem einzelnen Aggregat gar nicht mehr
vergessen werden. Ein Benutzer hat je Buchung höchstens *eine* Zeile darin
(entweder sie gehört ihm, oder er hat einen Anteil daran; mit sich selbst teilt
niemand), deshalb ist der Join zwischen beiden Fassungen eindeutig.

`recent_rows()` führt dagegen in Python zusammen: die Liste ist auf 50 Zeilen
gedeckelt, und sie braucht ihre Elemente ohnehin als Objekte. Ein UNION lieferte
Spalten, aus denen doch wieder nachgeladen werden müsste.

## Abos

Wiederkehrende Buchungen. `/abos` zeigt sie als Gitter, angelegt und geändert
wird über `/api/subscriptions`. Ein Abo ist **keine Buchung**, sondern die
Vorschrift, nach der welche entstehen — was daraus wird, ist eine gewöhnliche
Zeile in `transactions` mit `source='subscription'`.

Deshalb kostet das Feature **keine Änderung an `transactions`**: das
`source`-Muster trägt es, und mit
`external_id = '<abo_id>:<fälligkeitsdatum>'` fängt die vorhandene Klammer
`UNIQUE (user_id, source, external_id)` jede doppelte Fälligkeit ab. Es gibt
bewusst keine Spalte `subscription_id` — eine neue Quelle fasst das Schema
nicht an. Der **Tag** steht im Schlüssel und nicht der Monat, damit derselbe
Aufbau wöchentliche und quartalsweise Abos ohne Sonderfall trägt.

### Hier bucht zum ersten Mal die Maschine

Das ist der Bruch mit dem Rückgrat dieser App, und er gehört benannt: OCR endet
nie auf `done` (erzwungen in `OCRResult.__post_init__`), die LLM-Schicht
schreibt ausschließlich Vorschläge, die Prüfseite wartet auf einen Klick.
Sonst kommt **nichts** ohne einen Menschen in die Zahlen. Ein Abo schon.

Der Preis dafür ist eine bestimmte Sorte Fehler: du kündigst Netflix, vergisst
das Abo, und die App bucht monatelang Ausgaben, die es nicht gibt. Der Saldo
driftet lautlos von der Realität weg — und der Saldo ist die große Zahl auf der
Startseite.

Das Gegengewicht ist **`ends_on`, auch rückwirkend**: wer zu spät kündigt,
trägt das Enddatum nach, und die Buchungen danach verschwinden wieder. Genau
deshalb sind die vier Bremsen unten kein Beiwerk, sondern der Grund, warum die
Automatik tragbar ist. Wer sie wegoptimiert, hat das Feature nicht billiger
gemacht, sondern seine Begründung entfernt.

### Fälligkeiten stehen nirgends

Es gibt kein `next_due`, das fortgeschrieben würde. Was offen ist, ist die
Differenz aus `due_dates()` und den vorhandenen `external_id`-Werten —
dieselbe Entscheidung wie beim Zeilenparser („Nichts wird gespeichert, jeder
Aufruf rechnet neu"). Ein gespeicherter Zeiger müsste nach jedem Ausfall, jeder
Korrektur und jedem rückwirkenden Enddatum nachgezogen werden.

Daraus folgt der Auslöser: **es gibt keinen Scheduler und es braucht keinen.**
Der Nachhol-Lauf hängt als BackgroundTask an `require_session` in
`app/web/views.py` — an der Dependency und nicht in den einzelnen Handlern,
damit eine neue Seite ihn nicht vergessen kann. Weil die Fälligkeiten
abgeleitet und die Schlüssel eindeutig sind, ist er von Natur aus idempotent:
zwei Tabs gleichzeitig laufen in den IntegrityError und werden geschluckt, ein
LXC, der drei Tage aus war, bucht beim ersten Seitenaufruf korrekt datiert nach.

Der Preis: wer die App zwei Monate nicht öffnet, hat zwei Monate lang keine
Abo-Buchungen in der DB. Sie erscheinen in dem Moment, in dem er hinsieht — mit
dem richtigen Datum. Für Auswertungen ist das folgenlos, weil niemand sie sieht,
ohne die Seite zu öffnen. Wer per Shortcut arbeitet, ruft
`POST /api/subscriptions/catch-up` auf.

### Der Rhythmus

`interval_unit` (`week` | `month` | `year`) mal `interval_count`, dazu
`anchor_day` und bei Jahresrhythmus `anchor_month`. Kein RRULE aus dem
iCal-Umfeld: das wäre eine Abhängigkeit und ein Parser für einen Haushalt mit
zehn Abos.

Zwei Eigenschaften der Kalenderrechnung sind nicht verhandelbar, beide in
`app/services/subscriptions.py` und beide mit Test:

- **Gerechnet wird auf dem Monatsindex, geklemmt erst danach.** Wer den
  Monatsschritt auf das jeweils geklemmte Vordatum addiert, bekommt
  `31.01. → 28.02. → 28.03. → 28.04.`: das Abo wandert nach einem kurzen
  Februar dauerhaft nach vorn. Richtig ist `31.01. → 28.02. → 31.03.`
- **Geklemmt wird nach unten, nie nach oben.** Der 31. im Februar wird zum 28.,
  nicht zum 3. März. Ein in den Folgemonat gerutschter Termin läge in der
  falschen Spalte der Monatsbalken, und das fällt Monate später auf.

`booked_at` ist lokale Mitternacht des Fälligkeitstags, nach UTC gedreht — die
Rundreise, die `booked_at AT TIME ZONE 'Europe/Berlin'` in der Auswertung
ohnehin macht. `REPORT_TZ` kommt dafür aus `reporting.py` und wird nicht
danebengestellt; eine zweite Festlegung derselben Zone wäre der Driftfall, bei
dem eine Abo-Buchung am Monatsersten in einer Ansicht im März und in der
anderen im Februar landet.

### Kündigen, auch zu spät

`ends_on` ist die letzte Fälligkeit, **inklusive**, und darf in der
Vergangenheit liegen. Dabei werden bereits erzeugte Buchungen wieder entfernt —
die einzige Stelle in dieser App, an der eine Buchung gelöscht wird.

Vertretbar ist das, weil die App nur zurücknimmt, was sie **selbst** behauptet
hat: sie hat auf die Annahme hin gebucht, der Vertrag laufe noch. Streng auf
`source='subscription'` begrenzt, mit Vorschau (`POST …/end/preview` ändert
nichts) und vier Bremsen:

1. **Vorschau vor dem Löschen.** Die Zahl steht vor dem Klick auf dem Schirm.
2. **Ein ausgeglichener Anteil blockiert** (`settled_at`) — es ist echtes Geld
   geflossen.
3. **Ein angehängter Beleg blockiert.** `attachments.transaction_id` ist
   `ON DELETE SET NULL`, der Beleg käme sonst als ungebucht nach `/pruefen`
   zurück.
4. **`keep_transaction_ids` lässt einzelne stehen** — für „zu spät gekündigt,
   aber die Julizahlung ist wirklich abgebucht worden".

**Löschen eines Abos löscht keine Buchungen.** Wer die loswerden will, setzt
ein Enddatum. Die Regel wegzuwerfen darf nicht rückwirkend jeden betroffenen
Monat schrumpfen lassen.

### Was sich ändern darf und was bleibt

Eine Änderung am Abo wirkt ab der **nächsten** Fälligkeit. Bereits erzeugte
Buchungen bleiben stehen — auch bei einer Preisänderung, und deshalb braucht es
keine Preishistorie: **die Buchungen sind die Preishistorie.** Dieselbe Regel
wie bei `line_items.category`, aus demselben Grund.

Das gilt auch für den hinterlegten Anteil (`share_counterpart_id`,
`share_mode`): jede erzeugte Buchung bekommt ihn mit, ein Wechsel gilt ab der
nächsten. Gebaut wird er im Lauf selbst und nicht über `shares.create_share()`
— die Funktion committet intern und risse den Lauf in viele
Einzeltransaktionen. Die Rechenvorschrift (`amount_for_mode`) kommt trotzdem
von dort, damit es davon eine gibt; zu verteilen ist nichts, eine Abo-Buchung
hat keine Elemente.

`share_counterpart_id` ist `ON DELETE SET NULL`, und deshalb steht auf der
Paarung „Gegenpart und Modus gemeinsam" **kein CHECK**: Postgres macht aus dem
SET NULL ein UPDATE, ein CHECK ließe daran die ganze Benutzerlöschung
scheitern. Geprüft wird im Schema; `shares_automatically` verlangt ohnehin
beides, ein zurückgebliebener Modus ohne Gegenpart teilt einfach nicht mehr.

### Notbremse und Vorschau

Über `MAX_BOOKINGS_PER_RUN` (400) offenen Fälligkeiten bucht der Lauf **gar
nichts** und schreibt `log.error` mit dem verdächtigen `starts_on`. Kürzen wäre
in beide Richtungen schlechter: die neuesten 400 lassen eine Lücke, die kein
späterer Lauf schließt, die ältesten 400 lassen das Abo bei jedem Seitenaufruf
ein Stück weiter durch seine eigene Vergangenheit kriechen.

Der Regelfall ist vorher abgefangen: `POST /api/subscriptions/preview`
antwortet, ohne zu speichern, und das Formular zeigt beim Tippen „legt
rückwirkend 80 Buchungen an". Das ist der Schutz vor „Netflix seit 2019" — der
Mensch entscheidet, nicht eine stille Deckelung.

### Fixkosten pro Monat

`monthly_cents()` rechnet den Betrag auf einen Monat um. Bei Monaten und Jahren
exakt, **bei Wochen eine Näherung** (52/12 ≈ 4,33): wer wöchentlich zahlt,
zahlt in einem langen Monat fünfmal. Die Kennzahl beantwortet „womit muss ich
ungefähr rechnen"; was tatsächlich gebucht wurde, steht in der Auswertung.

Ausgaben und Einnahmen stehen getrennt — ein Gehalt als Abo rechnete die
Fixkosten sonst klein —, und Währungen werden nicht addiert, dieselbe Regel wie
auf der Auswertungsseite.

**In der Saldokurve taucht nichts davon als Prognose auf.** Die Kurve endet
heute (siehe „Die Kurve selbst"), und eine gestrichelte Fortsetzung nähme genau
diese Aussage kaputt.

### Icons

Die Kachel mit dem Anfangsbuchstaben ist der Normalfall, nicht der Notbehelf:
sie braucht kein Netz und funktioniert immer. Der Farbton kommt aus dem Namen
über **sha256, nicht über `hash()`** — Pythons `hash()` ist für Strings pro
Prozess zufällig gesalzen, die Farbe wechselte sonst bei jedem Neustart des
Containers.

Darauf zwei Aufsätze: eine Domain angeben (`POST …/icon/fetch` holt einmalig
`apple-touch-icon.png` → `-precomposed` → `favicon.ico` direkt beim Dienst) oder
selbst ein Bild hochladen. Danach liegt die Datei unter
`<DATA_DIR>/subscriptions/<user_id>/<abo_id>.<ext>`, mit dem Benutzer im Pfad
wie bei den Belegen, und die App braucht dafür kein Netz mehr.

**Kein Favicon-Dienst eines Dritten.** `google.com/s2/favicons` hätte die
bessere Trefferquote und meldete Google Stück für Stück, welche Abos hier
laufen.

Die Domain kommt aus einem Eingabefeld, deshalb drei Vorsichtsmaßnahmen in
`app/services/subscription_icons.py`:

- **Nur öffentliche Ziele**, geprüft an der *aufgelösten Adresse* und bei jeder
  Umleitung erneut (`follow_redirects=True` wäre kürzer und falsch — eine
  erlaubte Domain dürfte dann per 302 auf `127.0.0.1` zeigen). Das ist kein
  Angriffsszenario bei drei Konten, aber ein Vertipper soll die App nicht an
  `ocr:8080` klopfen lassen. Es bleibt ein Zeitfenster zwischen Auflösen und
  Verbinden; wasserdicht wäre nur ein eigener Socket-Hook.
- **Der Inhalt entscheidet, nicht der Header.** Eine HTML-Fehlerseite mit
  `Content-Type: image/png` ist keine Seltenheit — erkannt wird an den Magic
  Bytes.
- **Kein SVG.** In einem `<img>` wäre es harmlos, aber die Bild-URL ist direkt
  aufrufbar, und dort rendert der Browser SVG als Dokument samt `<script>` —
  unter unserer eigenen Herkunft.

Ein Icon lässt sich erst **nach** dem Speichern setzen: die Datei liegt unter
der Abo-ID, und die gibt es vorher nicht. Das Formular sagt das; die Alternative
wäre ein Zwischenspeicher für hochgeladene Bilder gewesen — ein zweiter Zustand
für einen Nebenschauplatz.

## Auswertung

`/` ist die Startseite und zeigt einen Monat oder ein Jahr: einen farbigen
Kopfblock mit der großen Saldo-Zahl und dem Saldoverlauf, darunter drei
Kennzahlen-Karten, einen Ring „wohin geht das Geld", zwölf Monatsbalken und
zwei Ranglisten. Gerechnet wird in `app/services/reporting.py`, elf Aggregate,
keine Schleife über Buchungen. Die Buchungsliste liegt auf `/buchungen`; `/auswertung` bleibt
als 307-Umleitung auf `/` bestehen, damit alte Lesezeichen weiter funktionieren.

Gerechnet wird über den **Ledger**, nicht über `transactions`: eine geteilte
Buchung zählt hier mit dem eigenen Anteil, ein übernommener Anteil zählt mit.
Die Aggregate sehen deshalb `ledger.transactions(user_id)` bzw.
`ledger.items(user_id)`, wo früher die Tabellen standen — Begründung unter
„Geteilte Kosten / Der Ledger".

**Die große Zahl in der Mitte ist kein Kontostand.** Sie ist die Summe aller je
erfassten Buchungen, den eigenen Anteil an geteilten eingerechnet. Einen Kontostand kann diese App nicht kennen — es gibt
keine Bankanbindung, und es soll auch keine geben (siehe „Bewusst nicht
gebaut"). Wer einen will, bucht einmalig einen Anfangsbestand als ganz normale
Buchung (`source='manual'`); ab dann *ist* die Summe der Kontostand, solange
wirklich alles erfasst wird. Der Satz unter dem Ring sagt das ausdrücklich, und
er gehört dorthin: eine große Zahl ohne Beschriftung wird als Kontostand
gelesen, egal was man gemeint hat.

Der Ring zeigt eine Periode, die Mitte einen Bestand. Zwei verschiedene Dinge in
einem Bild sind vertretbar — unbeschriftet wären sie eine Falle.

### Der Kopfblock

Navigation, Kontextzeile, Umschalter, die große Zahl und der Saldoverlauf
stehen in **einer** farbigen Fläche, die von Fensterkante zu Fensterkante
läuft. Der Graph gehört dazu und endet bündig an der Unterkante des Blocks; er
liegt **nicht** über dem Layout. Eine frühere Fassung ließ die Kurve als dünne
graue Linie über Karten und Text laufen — das war der Fehler, den dieser
Aufbau behebt.

Der Ausbruch aus der Inhaltsspalte läuft über `margin-inline: calc(50% - 50vw)`
und ein `.head-inner`, das mit `max-width: 62rem` und `1rem` Polster wieder
genau auf die 60rem-Kante von `<main>` einrückt. Deshalb steht auf
`body` ein `overflow-x: clip` — `50vw` zählt die Scrollleiste mit und liefe
sonst um deren Breite über. `clip` statt `hidden`, weil `hidden` einen
Scroll-Container erzeugt und `position: sticky` auf anderen Seiten bricht.

Die Navigation steht auf dieser Seite **im** Block. Sie liegt dafür in
`_nav.html` und wird über den Jinja-Block `nav` gesteuert: base.html rendert
sie oben in `<main>`, die Auswertung leert den Block und bindet sie selbst im
Kopf ein. Zwei Kopien der Linkliste wären der klassische Driftfall.

Der Übergang zum Inhalt ist gestaffelt: die Kennzahlen-Karten ragen mit
`-1.6rem` in die Fläche hinein. Vier Maße hängen dabei aneinander —
`CURVE_PAD_BOTTOM` (38 %), die Mindesthöhe des Graphen (`10rem`), der Abstand
der Datumsmarken vom unteren Rand (`2rem`) und eben dieser Überstand. Wer eines
ändert, prüft die anderen drei: die Marken müssen unter dem Tiefpunkt der
Kurve und über der Kartenkante bleiben, und auf `10rem` Bauhöhe ist das die
engste Stelle.

### Die Kurve selbst

Der **kumulierte** Saldo, gefenstert auf die gewählte Periode. Monat → ein
Punkt je Tag, Jahr → ein Punkt je Monat. Flächendiagramm: die Fläche läuft nach
unten in die Kopffarbe aus, damit an der Unterkante keine harte Kante steht,
die Linie ist hell und 3 px stark mit runden Enden. Keine Achsen, kein Gitter,
keine Y-Achse — nur Kurve, Fläche und Datumsmarken. Sie ist `aria-hidden`; die
lesbare Fassung steht wie bei jeder anderen Grafik unter „Zahlen als Tabelle".

Endpunkt-Kreis und „Heute"-Fähnchen sind **HTML**, kein SVG: das Bild wird mit
`preserveAspectRatio="none"` gezogen, und darin würde aus dem Kreis eine
Ellipse und aus der Schrift verzerrte Schrift. Beide werden über `left`/`top`
in Prozent platziert — dieselbe 0…100-Skala, die auch der viewBox benutzt.
„Heute" steht nur in der laufenden Periode dort; auf einem abgeschlossenen
Monat trägt der letzte Punkt sein eigenes Datum.

`CURVE_INSET_X` hält links und rechts 3 % frei, Linie und Fläche laufen von
dort waagerecht bis an den Blockrand weiter. Ohne diesen Rand hinge der halbe
Endpunkt-Kreis außerhalb, und eine Kurve, die exakt an der Kante aufhört, sieht
abgeschnitten aus statt angeschnitten.

Vier Festlegungen, die man kennen muss:

- **Der erste Punkt ist der Stand *vor* der Periode**, nicht null. Ohne ihn
  finge jede Kurve bei der ersten Buchung des Monats an und behauptete einen
  Sprung aus dem Nichts.
- **Sie endet heute, nicht am Monatsende.** Eine waagerechte Linie über die
  restlichen zwei Wochen liest sich als „da kommt nichts mehr" statt „das ist
  noch nicht passiert". `_elapsed_steps()` leitet das aus `elapsed_days` ab.
- **Ihr letzter Punkt ist `cumulative_cents`** — dieselbe Zahl wie in der
  Ringmitte. Zwei Elemente derselben Seite mit verschiedenen Zahlen für
  dieselbe Sache machen beide unbrauchbar. Ein Test hängt daran.
- **Die Nulllinie wird nur gezeichnet, wenn die Null im Bild liegt.** Eine
  Grundlinie am unteren Rand, wo in Wahrheit 1.200 € stehen, wäre genau die
  stille Falschaussage, gegen die diese Seite sonst überall abgesichert ist.

Geometrie kommt fertig aus dem Service (`SaldoCurve.line`/`.area`/`.ticks`,
viewBox 0…100 in beiden Achsen). Das SVG wird mit `preserveAspectRatio="none"`
über die Kopfzone gezogen — deshalb `vector-effect="non-scaling-stroke"`, sonst
wäre die Strichbreite je nach Fensterbreite eine andere. Aus demselben Grund
holt sich der Farbverlauf seine Farbe über `currentColor` aus dem Stylesheet:
eine CSS-Variable in einem SVG-*Attribut* (`stop-color="var(…)"`) wird nicht
aufgelöst.

`build_report()` nimmt für Tests ein `now`; im Betrieb bleibt es leer. „Bis
heute" steckt in `elapsed_days`, in der Kurvenlänge und im „Heute"-Fähnchen und
wäre sonst nur an einem echten Kalendertag prüfbar.

### Farbe

Der Kopf ist ein kühler, entsättigter Nachtblau-Verlauf (`--head-top` →
`--head-bottom`), oben dunkel, nach unten weicher. Der Seitengrund (`--page`)
ist ein sehr helles Echo derselben Familie, die Karten (`--bg`) liegen weiß
darauf. Dass `--page` und `--bg` getrennt sind, ist neu — vorher war beides
dasselbe Weiß.

**Rot und Grün bleiben den Beträgen in den Karten vorbehalten.** Im Kopf ist
alles weiß bzw. gedämpftes Weiß, auch die große Zahl, wenn sie negativ ist: das
Vorzeichen steht ohnehin davor. Eine rote Hero-Zahl nähme den Signalfarben
genau die Bedeutung, für die sie da sind.

Die große Zahl ist `report.saldo_cents`, darunter `saldo_delta_cents` — eine
eigene Kennzahl neben `expense_delta_cents`. Unter eine Saldo-Zahl die
*Ausgaben*differenz zu schreiben hieße, auf eine andere Zahl zu zeigen als die,
unter der sie steht. Die Kachelreihe darunter zeigt deshalb Einnahmen, Ausgaben
und Ø pro Tag, aber keinen Saldo mehr.

### Ausgaben sind hier positiv

In der DB ist eine Ausgabe negativ. Diese Seite beantwortet „wohin geht das
Geld", und ein Ring aus lauter Minuszeichen ist nur Lärm. Gedreht wird genau
einmal, in den Aggregaten. Ein Wert, der danach *trotzdem* negativ ist, bedeutet
etwas: die Warengruppe hat unterm Strich Geld zurückgebracht (Pfand, Coupon).

### Monatsgrenzen sind menschlich

Eine Buchung vom 1. März 00:30 Ortszeit steht als 28. Februar 23:30 in der DB
und gehört trotzdem in den März. Die Periodengrenzen werden lokal gebildet und
erst dann nach UTC gedreht; die Monatsbalken gruppieren über
`booked_at AT TIME ZONE '<zone>'`.

Welche Zone das ist, hängt am Konto und reist in `Period.tz_name` mit —
derselbe Weg wie `Period.lang`, aus demselben Grund. `REPORT_TZ` ist dabei vom
Gesetz zum **Vorgabewert** geworden; siehe „Zeitzone".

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

Genau daran hängt die Regel, dass ein Anteil **immer** auf die Elemente verteilt
wird, sobald es welche gibt: Ring und Aufschlüsselung ziehen sonst
unterschiedlich viel ab, und die Differenz landete wortlos im Resteimer „nicht
zugeordnet" — ein Betrag, der dort etwas ganz anderes bedeutet.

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

Seit August 2026 gibt es die Rampe in **vier Farbtönen** — siehe „Themes". An
der Begründung ändert das nichts: es bleibt eine Ordinal-Rampe in *einem* Ton,
nur eben in dem, den das Konto eingestellt hat.

Die Prozentanteile summieren sich auf **exakt 100,0 %** — der letzte trägt die
Rundungsdifferenz. Steht unter einer Legende erst einmal „99,7 %", glaubt
niemand mehr der Tabelle.

### Kein zweiter Lesepfad

Alles wird serverseitig gerendert, das Drilldown-Fenster wie in der
Buchungsliste als `<template>` pro Segment. Kein Token, kein `fetch`, und die
Formatierung von Geld bleibt im Template. Jede Grafik hat ihren Tabellenzwilling
unter „Zahlen als Tabelle" — die Fassung, die ohne Farbe, ohne Maus und im
Ausdruck funktioniert.

## Zeitzone

`users.timezone` (Migration 0011, Text mit `server_default 'Europe/Berlin'`,
kein Postgres-Enum — dieselbe Regel wie bei `language` und den Statuswerten).
Umgestellt wird im Einstellungsfenster über `POST /api/me/timezone`. Das
Vokabular steht in `app/services/timezones.py`.

**Gespeichert wird weiterhin ausschließlich UTC.** Die Zone entscheidet nur,
wie ein Zeitstempel *gelesen* wird — und zwar an zwei Stellen, die
zusammengehören:

- was in der Oberfläche steht (die Jinja-Filter `datum` und `zeitpunkt`),
- **in welchen Monat eine Buchung fällt** (`Period.tz_name`, die Monatsbalken,
  die Abo-Fälligkeiten).

Nur das erste zu drehen wäre die teuerste Halbheit, die hier möglich ist: eine
Buchung stünde sichtbar am 2. März und zählte im Februar mit. Ein Test hält
beides an derselben Buchung fest.

Der Vorgabewert ist `Europe/Berlin` und das ist keine Beliebigkeit: genau das
stand bis August 2026 als `reporting.REPORT_TZ` fest im Code. Ein Konto, das
nie etwas einstellt, verhält sich danach exakt wie vorher — alles andere hätte
rückwirkend jede Auswertung anders aussehen lassen.

Vier Dinge, die daran hängen:

- **Tolerant beim Lesen, eng beim Schreiben.** `normalize()` fällt bei einem
  kaputten Wert still auf die Vorgabe zurück; `POST /api/me/timezone` antwortet
  auf eine unbekannte Zone mit 422. Dieselbe Aufteilung wie bei
  `i18n.normalize()`, und aus demselben Grund.
- **Geprüft wird gegen `zoneinfo`, nicht gegen die Auswahlliste.**
  `COMMON_TIMEZONES` ist eine Handauswahl von rund fünfzig Zonen — die volle
  IANA-Liste hat gut vierhundert Einträge und ist eine Auswahlliste, in der
  niemand etwas findet. Wer `Pacific/Chatham` braucht, setzt sie über die API;
  das Formular hängt einen so gesetzten Wert vorn an, wie beim Zahlart-Feld.
- **Kein CHECK in der DB.** Die Zonendatenbank ändert sich mehrmals im Jahr,
  und ein CHECK darauf wäre eine Migration bei jedem tzdata-Update.
- **Die Abos haben weiterhin keine eigene Zone.** `booked_at_for()` bekommt
  dieselbe wie die Auswertung durchgereicht. Eine zweite Festlegung wäre der
  Driftfall, bei dem eine Abo-Buchung vom Monatsersten in der einen Ansicht im
  März und in der anderen im Februar landet.

### Die drei Eingabefelder rechnen an einem Ort

`/neu`, die Prüfseite und der Bearbeiten-Dialog haben je ein
`datetime-local`-Feld. Alle drei zeigen und lesen **Wanduhrzeit in der Zone des
Kontos**; die Umrechnung steht als `I18N.toLocalField` / `.fromLocalField` in
`base.html` und nirgends sonst. Vorher hatte jede Seite ihre eigene Fassung —
zwei über den Browser-Offset, eine über UTC.

Der Offset kommt aus `Intl` (`timeZoneName: 'longOffset'`) und nicht aus einer
Tabelle: er hängt vom Zeitpunkt ab, und ein im Sommer abgelesener Wert wäre im
Winter eine Stunde daneben. `fromLocalField` iteriert deshalb zweimal — der
gesuchte Zeitpunkt bestimmt den Offset, mit dem man ihn ausrechnet.

**Die Zone des Browsers zählt dabei nicht**, mit genau einer Ausnahme: auf der
Anmeldeseite gibt es noch kein Konto, dort steht `tz: null` und `Intl` nimmt
die des Browsers. Dieselbe Ausnahme wie bei `Accept-Language`, und aus
demselben Grund.

## Themes

Vier Farbwelten: **Nachtblau** (das bisherige Aussehen), **Graphit**, **Moos**
und **Pflaume**. `users.theme` (Migration 0012), umgestellt im
Einstellungsfenster über `POST /api/me/theme`. Die Schlüssel stehen in
`app/services/themes.py`, die Paletten als CSS in `base.html` — Farbe gehört
ins Stylesheet, nicht in eine Python-Konstante.

**Das Thema wählt den Farbton, nicht die Helligkeit.** Ob die helle oder die
dunkle Fassung greift, entscheidet weiterhin `prefers-color-scheme`. Zwei
getrennte Einstellungen wären zwei Fragen für eine Entscheidung, und eine App,
die die Systemeinstellung übergeht, steht nachts als Leuchtkasten da.

`data-theme` sitzt am `<html>` und nicht am `<body>`: die Variablen müssen auf
`:root` gelten, bevor der Seitengrund gezeichnet wird. **Nachtblau trägt kein
Attribut** — es ist die Fassung auf blankem `:root` und greift damit auch, wenn
der Wert fehlt oder unbekannt ist. Ein eigener Block dafür sagte dasselbe ein
zweites Mal.

### Die Rampen sind gedreht, nicht erfunden

Die Ringrampe von Nachtblau ist gegen echte Flächen gemessen (siehe „Warum der
Ring einfarbig verläuft"). Die drei neuen übernehmen deren **Helligkeitsfolge
exakt** und ändern nur Farbton und Sättigung. Abhebung gegen die Fläche,
Schrittabstand und Monotonie sind damit strukturell dieselben und mussten nicht
neu erraten werden.

Das ist keine Bequemlichkeit, sondern die einzige Art, das hier billig richtig
zu bekommen: eine frei gewählte Rampe fällt in genau einem der beiden Modi
durch, und das merkt man beim Hinsehen nicht. Grün und Violett sind zusätzlich
gedämpft — bei gleicher Luminanz wirken sie greller als Blau.

`tools/themes/` hält das Verfahren lauffähig: `rampe.py` dreht eine Rampe auf
einen neuen Farbton, `palette.py` misst gegen Nachtblau. Wer eine fünfte Welt
ergänzt, geht denselben Weg. `tests/test_themes.py` prüft danach jede Palette
auf Vollständigkeit, Monotonie, Textkontrast und die Kennzahlen der Referenz.

Zwei Dinge, die dabei **nicht** mitwandern:

- **`--neg` und `--pos` bleiben in allen Themes dieselben.** Sie sind
  Signalfarben und keine Dekoration; ein Minusbetrag in Moosgrün wäre der
  Punkt, an dem Rot und Grün ihre Bedeutung verlieren.
- **`--ring-rest` bleibt neutral.** „Sonstiges" ist keine Kategorie, und ein
  Grauton behauptet auch keine. Genau deshalb hat Graphit eine Rampe in
  **Bronze** statt in Grau — grau wäre sie von „Sonstiges" nicht zu
  unterscheiden.

Die Vorschautupfer in der Auswahl sind die einzige Wiederholung: die Auswahl
zeigt alle vier Themen gleichzeitig, während `:root` immer nur eines trägt, ein
`var(--ring-2)` zeigte also viermal dieselbe Farbe. Sie stehen deshalb als
Literale im Stylesheet — und ein Test hält fest, dass jeder Tupfer wirklich in
der Rampe seines Themas vorkommt.

## Sprachen

Die Oberfläche gibt es auf **Deutsch, Englisch und Spanisch**. Deutsch ist die
Ausgangssprache: die Sätze in `app/i18n/de.py` sind die ursprünglichen, `en.py`
und `es.py` sind daraus übersetzt. Wer einen Text ändert, ändert ihn dort
zuerst und zieht die beiden anderen nach.

Kein gettext, keine `.po`, kein Kompilierschritt — flache Dicts in Python,
mit dem Code deployt. Derselbe Grund wie beim fehlenden JS-Framework: auf
diesem Host soll nichts gebaut werden müssen, damit die Seite läuft.

### Übersetzt wird die Oberfläche, nicht die Daten

Die wichtigste Grenze in diesem Kapitel. Kategorien (`Lebensmittel`),
Warengruppen (`Käse`) und Händlernamen stehen als **Freitext in der
Datenbank** — teils in Tabellen, die sich alle Benutzer teilen. Sie zu
übersetzen hieße, dass derselbe Einkauf je nach eingestellter Sprache in zwei
verschiedene Ringsegmente fällt und das Wörterbuch zwei Einträge für denselben
Artikel bekommt.

Deshalb bleiben auch die **Beispiele in Platzhaltern** (`Käse`,
`BADEJUNGE SCH.`, `Lebensmittel`) in allen Sprachen gleich: ein übersetztes
Beispiel lädt dazu ein, dasselbe Fach ein zweites Mal unter anderem Namen
anzulegen. Übersetzt sind nur die Eimer, die die Auswertung *selbst* erfindet —
„ohne Warengruppe", „Sonstiges", „nicht zugeordnet".

**Die Zahlart ist die eine Ausnahme, und sie bestätigt die Regel.** Sie stand
bis August 2026 mit auf der Liste oben. Der Unterschied zu den anderen drei:
sie tippt niemand. Sie kommt aus einem `<select>` mit sechs Werten, die diese
App selbst erfunden hat — damit ist sie dieselbe Sorte Text wie „Sonstiges"
und nicht dieselbe wie `Käse`. Die Trennlinie verläuft also nicht zwischen
Oberfläche und Datenbank, sondern zwischen **was ein Mensch eingetippt hat**
und **was die App vorgegeben hat**. Details im nächsten Abschnitt.

Aus demselben Grund bleiben die **Adressen deutsch** (`/neu`, `/pruefen`,
`/geteilt`). Sie sind kein Text: übersetzt bräuchte jede Seite drei davon plus
Umleitungen, und ein Lesezeichen zeigte nach dem Sprachwechsel ins Leere.

### Zahlarten: Schlüssel in der Spalte, Etikett im Katalog

Seit Migration 0009 steht in `transactions.payment_method` und
`subscriptions.payment_method` ein **Schlüssel** (`cash`, `direct_debit`), und
was der Mensch liest, kommt aus `payment.<schlüssel>` im Katalog. Das
Vokabular steht in `app/services/payment_methods.py`.

`girocard` bleibt in allen drei Sprachen `girocard` — Produktname, keine
Beschriftung, dieselbe Zurückhaltung wie bei den Adressen.

Vier Dinge, die daran hängen:

- **Die Spalte bleibt Freitext.** Kein Enum, kein CHECK, keine 422 auf einen
  unbekannten Wert: über die API schreiben Shortcuts und `curl`, und eine
  Sperre für einen Nebenschauplatz wäre teurer als ein fremder Wert in der
  Liste. Beim Lesen ist `label()` deshalb nachsichtig und reicht Unbekanntes
  **roh** durch. Tolerant beim Lesen, eng beim Schreiben aus dem Formular —
  dieselbe Aufteilung wie bei `i18n.normalize()`.
- **`canonical()` sitzt an der API-Grenze**, in den Pydantic-Schemas, wo auch
  Euro zu Cent werden. Es hebt die sechs deutschen Beschriftungen von vor 0009
  auf ihren Schlüssel (`Bargeld` → `cash`, groß/klein egal) und lässt alles
  andere stehen. Ohne diesen Rückweg schriebe jeder Shortcut, der gegen die
  alte Oberfläche gebaut wurde, ab sofort einen zweiten Wert für dieselbe
  Karte, und die Buchungsliste zeigte zwei Zahlarten, wo eine gemeint ist.
- **Die Liste steht an einem Ort** (`_zahlarten.html`, eingebunden von `/neu`,
  `/pruefen`, `/abos` und dem Bearbeiten-Dialog). Dass die Prüfseite kein
  „Überweisung" anbietet — zu einer Überweisung gibt es selten einen Bon —,
  ist eine Aussage über die Seite und steht deshalb als
  `RECEIPT_PAYMENT_METHODS` im Service, nicht als zweite Liste im Template.
- **Der Bearbeiten-Dialog ist jetzt ein `<select>`.** Er war ein Textfeld mit
  `datalist`, damit ein Freitextwert aus der API nicht beim ersten Speichern
  still umgeschrieben wird. Mit Schlüsseln in der Spalte geht das nicht mehr:
  das Feld zeigte den rohen `cash`. Der Ausweg ist derselbe wie im
  Abo-Formular — ein unbekannter Wert wird als eigene Option vorn angehängt
  und bleibt damit sichtbar und unverändert.

Angezeigt wird ausschließlich über den Jinja-Filter `zahlart`. Ein
`t('payment.' ~ key)` im Template hätte dasselbe getan und wäre am
Schlüssel-Scanner in `tests/test_i18n.py` vorbeigelaufen, der nur literale
Strings sieht; `tests/test_zahlarten.py` prüft die Vollständigkeit deshalb
selbst.

**Die Kategorie folgt bewusst nicht.** Sie ist Freitext mit `datalist`, und die
Auswertung gruppiert nach dem Namen — eine halb übersetzte Liste ergäbe zwei
Ringsegmente für dasselbe Fach. Übersetzbar wäre sie erst mit einer stabilen
Identität, und das ist die Kategorienverwaltung unter „Bewusst nicht gebaut".

Der Weg dorthin war ein anderer: seit Migration 0010 gehört das
Kategorienvokabular **einem Benutzer**, und neue Konten fangen leer an. Damit
gibt die App keine deutschen Fächer mehr an jemanden aus, der auf Spanisch
arbeitet — er tippt seine eigenen. Übersetzt wird deshalb trotzdem nichts:
was in der Spalte steht, hat ein Mensch geschrieben und bleibt stehen. Details
unter „Kategorie (Buchungsebene)".

### Die Sprache hängt am Konto

`users.language` (Migration 0006, Text mit `server_default 'de'`, kein
Postgres-Enum — dieselbe Regel wie bei den Statuswerten). Umgestellt wird im
Einstellungsfenster über `POST /api/me/language`, angelegt wahlweise gleich mit
`python -m app.users add lucas --language es`.

**Kein Cookie und keine Browsereinstellung**, mit genau zwei Ausnahmen: die
Anmeldeseite und die 401 der API. Dort gibt es noch kein Konto, also entscheidet
`Accept-Language` (`i18n.negotiate`). Überall sonst würde ein Header die Wahl
des Benutzers überstimmen, und die Oberfläche spränge um, sobald dieselbe Person
den Browser wechselt.

Beim **Lesen** ist `normalize()` tolerant und fällt still auf Deutsch zurück —
ein kaputter Wert in einer alten Zeile darf keine Seite abräumen. Beim
**Schreiben** wird hart geprüft: eine Auswahl, die stumm etwas anderes
speichert, als sie anzeigt, ist schlimmer als eine Fehlermeldung.

### Zahlen, Datum und die eine Formattabelle

`NUMBER_FORMATS` in `app/i18n/__init__.py` ist die einzige Quelle für Trenn- und
Dezimalzeichen. `app/money.py` liest sie, und base.html reicht sie als
`window.I18N.format` an JS weiter — deshalb ist das Einlesen eines Betrags im
Browser immer die Umkehrung der Anzeige auf dem Server. Auf einer englischen
Oberfläche tippt man `1,234.56`; mit einer festen deutschen Lesart würde daraus
lautlos 123.456,00 €.

Kein `locale.setlocale` (prozessweit, in einem async-Server ein Schalter mit
Fernwirkung) und kein `babel` (30 MB auf der Platte, die hier der Engpass ist).
Monatsnamen stehen als Katalogschlüssel und **nicht** über `strftime("%b")`:
das zöge sie aus der LC_TIME des Prozesses, und die steht im Container auf `C`.

Das Datum ist im Englischen und Spanischen bewusst kein `08/09/2026` — das liest
sich je nach Herkunft als 8. September oder als 9. August, und in einer
Buchungsliste ist das die Verwechslung, die niemand bemerkt. Deshalb steht dort
der Monatsname (`Aug 9, 2026`, `9 ago 2026`). Uhrzeiten bleiben in allen drei
Sprachen 24-stündig; sie stehen ausnahmslos in Tabellen und tragen ein „UTC"
daneben.

### Wo die Sprache herkommt

| Schicht | Weg |
| ------------------ | ------------------------------------------------------ |
| HTML-Seiten | `_context()` setzt `lang`; `t()` und alle Formatfilter sind `@pass_context` und holen sie von dort. Es gibt keinen Aufrufweg ohne Sprache. |
| Auswertung | reist in `Period.lang` mit — jedes Aggregat bekommt ohnehin die Periode |
| API-Fehler | `CurrentLanguage`, eine eigene Dependency |
| JS | `window.I18N`, serverseitig gerendert, nur der Teil unter `js.` |

`CurrentLanguage` ist **nicht** dasselbe wie `user.language` im Handler, und der
Unterschied ist ein echter Fehler gewesen: ein `session.rollback()` — etwa nach
der IntegrityError beim doppelten Teilen — lässt alle geladenen Objekte
verfallen, und der nächste Attributzugriff will nachladen. In einer
async-Session ist ein implizites Nachladen ein `MissingGreenlet` statt eines
Wertes, ausgerechnet in dem Zweig, der die Fehlermeldung baut. Dependencies
laufen vor dem Handler, also solange die Zeile frisch ist; danach ist es ein
`str`.

Fachliche Ausnahmen tragen deshalb einen **Katalogschlüssel statt eines
fertigen Satzes** (`ShareError`, `SumMismatch`, `ClassifierUnavailable`).
`str(exc)` bleibt trotzdem deutsch — das ist die Fassung fürs Log, und die soll
nicht davon abhängen, wer gerade angemeldet war.

### Was die Tests festhalten

`tests/test_i18n.py`. Eine fehlende Übersetzung sieht auf einer deutschen
Oberfläche völlig richtig aus, deshalb prüft das Modul vor allem
Vollständigkeit: gleiche Schlüsselmengen in allen drei Katalogen, gleiche
Platzhalter je Schlüssel, `.one` nie ohne `.other`, jeder im Template benutzte
Schlüssel existiert, und jede Seite rendert in jeder Sprache.

Zwei Kleinigkeiten, die daran hängen:

- Ein Schlüssel darf nicht auf `.other` enden, ohne die Mehrzahl von etwas zu
  sein — deshalb heißt der Sammelposten der Auswertung `report.other_bucket`.
- Jinja parst `{{ … }}` auch in einem JS-Kommentar. Ein Beispiel-Ausdruck in
  einem Kommentar innerhalb `<script>` bricht die Seite mit
  `TemplateSyntaxError`.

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

# Benutzer (es gibt keine Registrierungsseite)
docker compose exec api python -m app.users add lucas
docker compose exec api python -m app.users add maria --language es
docker compose exec api python -m app.users list
docker compose exec api python -m app.users passwd lucas
docker compose exec api python -m app.users token lucas --rotate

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
| `API_TOKEN`          | **Nur noch für Migration 0005** — Token des Bootstrap-Benutzers |
| `BOOTSTRAP_USER`     | Anmeldename für denselben, Default `admin`       |
| `DATA_DIR`           | Wurzel für Belege **und Abo-Icons**, Default `/data` |
| `LOG_LEVEL`          | `DEBUG` … `CRITICAL`                             |
| `RECEIPT_KEEP_COUNT` | Belegbilder je Benutzer auf der Platte           |
| `OCR_URL`            | `http://ocr:8080` — leer schaltet auf `NoopOCR`  |
| `OCR_TIMEOUT_S`      | Zeitgrenze pro Aufruf, Default 120               |
| `OCR_CONF_THRESHOLD` | Ab wann der Dienst die Drehung anzweifelt (0.70) |

`.env` ist in `.gitignore` und gehört dort auch hin.

## Bewusst nicht gebaut

Bankanbindung, PayPal, Kategorien-Verwaltung, Budgets, Reverse Proxy. Die
Struktur ist dafür offen gehalten (`source`-Muster, OCR-Protocol, nullable
`transaction_id`), aber nichts davon wird jetzt implementiert. Nicht
vorauseilend anfangen.

> **`user_categories` ist keine Kategorien-Verwaltung**, auch wenn seit
> Migration 0010 eine Tabelle dasteht. Sie hält den Startbestand je Benutzer
> und sonst nichts: kein Endpunkt, keine Oberfläche, kein Umbenennen, kein
> Löschen. Wer daraus eine Verwaltung machen will, muss vorher beantworten,
> was ein Umbenennen mit den Buchungen macht, die den Namen **kopiert** haben —
> und die Antwort darauf ist dieselbe wie im Wörterbuch-Kapitel: gar nichts,
> es sei denn, ein Mensch entscheidet es ausdrücklich.

Auch weiterhin nicht gebaut, obwohl es jetzt Benutzer gibt: Rollen und Rechte,
eine Benutzerverwaltung in der Oberfläche, eine Registrierungsseite, ein
Benutzerverzeichnis. Konten legt die CLI an, und wer teilen will, braucht die
Benutzer-ID vom Gegenüber.

> **Mehrbenutzer und geteilte Kosten standen hier einmal auf der Liste.** Das
> ist seit August 2026 überholt — beides ist gebaut, siehe „Auth" und
> „Geteilte Kosten". Was bleibt, ist die Grenze: geteilt wird ein *Schuldposten*
> neben der Buchung, keine gemeinsame Kasse. Es gibt **keine Buchung, die zwei
> Leuten gehört**, und das soll auch so bleiben. Dass beide Seiten sie seit
> August 2026 in ihrer Liste sehen, ändert daran nichts: die Zeile beim
> Gegenpart ist eine Ableitung aus dem Anteil, kein zweiter Datensatz. Wer
> daraus eine echte Buchung machen will, muss vorher beantworten, wer sie
> ändern darf, wessen Beleg daran hängt und was beim Löschen mit der anderen
> Hälfte passiert.

Ebenfalls bewusst offen geblieben, obwohl die Elementteilung danach aussieht:
**ein Anteil je Person und Buchung.** Wer nachträglich weitere Elemente mit
derselben Person teilen will, nimmt die Teilung zurück und teilt neu. Ein
zweiter Anteil daneben wäre der Fall, in dem niemand mehr sagen kann, ob eine
Buchung nun zu 50 % oder zu 120 % abgegeben ist.

Zu den **Abos** gehören drei Dinge, die es bewusst nicht gibt:

- **Keine Prognose in der Saldokurve.** Sie endet heute, und das ist eine
  Aussage („das ist noch nicht passiert"). Eine gestrichelte Fortsetzung aus
  bekannten Abos nähme ihr genau die.
- **Kein Scheduler, kein Cron, kein Worker.** Der Nachhol-Lauf hängt am
  Seitenaufruf. Wer hier einen Dienst ergänzt, braucht dafür einen Grund, den
  die abgeleiteten Fälligkeiten nicht schon erledigen.
- **Keine Erinnerung, keine Benachrichtigung.** Ein Abo, das bald fällig ist,
  meldet sich nicht — es bucht einfach. Wofür eine Vorwarnung gut wäre, ohne
  einen Weg, sie zuzustellen, ist offen.
