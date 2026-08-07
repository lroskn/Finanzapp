# OCR-Bake-off

Messgerüst für die Engine-Wahl. Vier Kandidaten gegen dieselben echten
Bon-Fotos, dieselbe Vorverarbeitung, dieselbe Bewertung.

**Entschieden ist es: docTR**, mit 18 von 19 Preiszeilen gegen 14 (RapidOCR,
PaddleOCR) und 9 (Tesseract). Das Gerüst bleibt trotzdem lauffähig, denn die
Entscheidung steht auf drei Bons — und der gesamte Vorsprung kommt von einem
davon, dem zerknitterten. Auf den beiden gut fotografierten sind alle drei
neuronalen Engines fehlerfrei.

`./run.sh doctr` baut **den Produktions-Service** aus `../../ocr`, nicht eine
Kopie davon. Ein Nachlauf misst damit genau die Engine, die auch läuft.

**Die vollständige Auswertung steht in [ERGEBNIS.md](ERGEBNIS.md)** — Zahlen je
Engine und je Bon, Modellverhalten im Einzelnen, Begründung der Wahl und die
Grenzen der Aussage.

```bash
# Ground Truth aus gebuchten Belegen nachziehen — kostet keine Tipparbeit
docker compose exec api python tools/ocr-bakeoff/export_groundtruth.py

./run.sh doctr            # eine Engine pro Lauf
./run.sh rapidocr --keep  # --keep behält das Image
python3 compare.py        # Tabelle über alle results/*.json
```

Eine Engine pro Lauf, und ohne `--keep` fliegt das Image danach weg — nicht aus
Ordnungsliebe: der LXC hat 16 GB Platte, PaddleOCR allein bringt über 3 GB mit.

## Der Vertrag

```
GET  /health         → {"ok": true, "model": "..."}
POST /ocr  (image)   → {"words": [{"text", "quad", "conf"}], "ms", "model"}
```

* `quad` — vier `(x, y)`-Punkte in Pixeln **des übergebenen Bildes**. Bewusst
  ein Viereck und kein Rechteck: Detektoren liefern gedrehte Kästen, und der
  Zeilenwinkel ist die Information, die ein schief fotografierter Bon braucht.
  Die Achsenparallele lässt sich daraus ableiten, umgekehrt nicht.
* `conf` — immer `0.0`–`1.0`. Engines mit anderer Skala rechnen im **Adapter**
  um, nicht im Harness: sonst müsste das Messgerüst jede Engine kennen.
* Die **Stückelung ist frei**. Tesseract und docTR liefern Wörter, die
  PP-OCR-Familie ganze Textzeilen. Der Zeilengrupperer arbeitet über die
  Geometrie, damit der Vergleich die Erkennung misst und nicht den Adapter.

Dieselben Typen stehen als `OCRWord`/`OCRPage` in `app/ocr/base.py` — das ist
der permanente Teil und der Grund, warum die Engine-Wahl reversibel bleibt.

## Aufbau

| Pfad                | Rolle                                                   |
| ------------------- | ------------------------------------------------------- |
| `../../ocr/preprocess.py` | Bildkette — dieselbe, die im Betrieb läuft          |
| `harness/metric.py`     | Zeilengrupperer und Bewertung                        |
| `harness/run.py`        | Treiber: Bon × Drehung → Engine → Ergebnis           |
| `groundtruth/*.json`    | Von Hand transkribiert, nach `sha256` benannt        |
| `engines/*/`            | Die unterlegenen Kandidaten hinter dem Vertrag oben  |
| `export_groundtruth.py` | Gebuchte Belege → Ground Truth, ohne Tipparbeit      |
| `results/*.json`        | Rohergebnisse, Zeile für Zeile nachvollziehbar       |

Das Harness liegt unter `tools/` und nicht in `app/`, weil Torch und Paddle im
Dependency-Baum der Anwendung nichts verloren haben.

## Ground Truth

Drei von Hand transkribierte Bons, 19 Artikelzeilen mit Preis. Der Nenner ist
klein — er taugt, um eine Engine zu **verwerfen**, nicht um zwei knappe
Kandidaten zu ranken.

**Er wächst von selbst.** `export_groundtruth.py` schreibt jeden gebuchten Beleg
als Ground-Truth-Datei: wer auf der Prüfseite bestätigt, hat die Positionen von
Hand eingetippt und gegen den Endbetrag geprüft — genau das, was hier als
Wahrheit gebraucht wird. Vorhandene Dateien werden nicht überschrieben
(`--force`, wenn doch).

Die Transkription prüft sich selbst: `check_sum()` rechnet die Positionen gegen
den gedruckten Endbetrag. Ein Tippfehler fällt dort auf, statt als stiller
Punktabzug für alle Engines gleichermaßen durchzulaufen.

Bewusst **nicht** in den Dateien: Adresse, Uhrzeit, Bon-Nummer, Kartendaten.
Für die Metrik zählen Händler, Artikelzeilen und Preise.

Preise stehen dort **unsigniert**, wie gedruckt. Das Vorzeichen kommt nicht vom
Bon, sondern von der Prüfseite (siehe CLAUDE.md) — die Ground Truth misst OCR,
nicht Buchungslogik.

`unpriced_rows` steht separat: Mengenzeilen (`1,448 kg x 2,29 EUR/kg`) und die
Beilagen des Five-Guys-Bons sind **keine** Positionen und gehören nicht in den
Nenner. Sie stehen trotzdem drin, weil sie die späteren Testfälle des
Zeilenparsers sind — eine Engine, die sie als Preiszeile liefert, produziert
Falschtreffer.

## Was gemessen wird

Die Rangfolge macht **eine** Zahl: *wie viele Artikelzeilen bekommen sauber
ihren Preis zugeordnet.* Der Preis muss exakt stimmen und im selben y-Band muss
Artikeltext stehen.

Die Namensähnlichkeit ist **nur Diagnose** und geht nicht in die Rangfolge ein:
das Wörterbuch mit Fuzzy-Lookup fängt Verleser ohnehin ab. Eine Engine, die
`BADEJUNCE SCH` liest, ist hier nicht schlechter als eine, die
`BADEJUNGE SCHB.` liest, solange der Preis daneben stimmt.

Dazu Installationsgröße, Kaltstart, Laufzeit pro Bild und RAM-Spitze.

### Die drei Trefferspalten

`compare.py` zeigt drei, weil sie drei verschiedene Fragen beantworten:

* **`@0°`** — bei korrekt ausgerichtetem Bild. Die betrieblich relevante Zahl.
* **`Konf.`** — wenn die Drehung nach der Engine-Konfidenz gewählt wird. Weicht
  das von `@0°` ab, taugt die Konfidenz dieser Engine nicht als Auswahlkriterium.
* **`best.`** — Obergrenze über alle vier Drehungen. Reine Diagnose: im Betrieb
  gibt es keine Ground Truth, die sie erreichbar macht.

Die Drehung wird **nicht** nach den Treffern gewählt. Das wäre ein Orakel, das
die Engine im Betrieb nicht hat.

## Warum vier Drehungen

Alle drei Testfotos liegen im Pixelpuffer quer — so hält man ein Handy über
einen langen Bon. Sie tragen aber `EXIF-Orientation=6`, und `exif_transpose` in
der Vorverarbeitung richtet sie auf. Bei der Engine kommen sie also aufrecht an.

Der Vier-Winkel-Durchlauf bleibt trotzdem: er ist das neutrale Instrument (jede
Engine bekommt dieselben vier Chancen, keine wird durch ihre eingebaute
Winkelbehandlung bevorzugt), und Bilder ohne EXIF-Tag — Screenshots,
umgespeicherte Dateien — kommen real vor.

## Stolpersteine der Kandidaten

Aufgeschrieben, damit sie niemand zweimal durchläuft:

* **rapidocr** hängt an `opencv-python` mit Qt- und X11-Bindings; ohne
  `libxcb` scheitert schon der Import. Getauscht gegen `opencv-python-headless`.
* **paddleocr** — `paddlepaddle 2.6.2` segfaultet auf diesem Host bei
  `import paddle`, unter Python 3.12 wie 3.11, mit `numpy<2` wie mit numpy 2,
  und nicht mangels AVX. Deshalb die 3.x-Reihe mit anderer API. Die braucht
  zusätzlich `paddlex[ocr]` **und** das volle `opencv-contrib-python` samt
  `libgl1` — der Headless-Tausch von oben lässt den Konstruktor mit
  `requires additional dependencies` abbrechen.
* **docTR** würde über `python-doctr[torch]` die kompletten CUDA-Bibliotheken
  ziehen (~2 GB, auf einem Host ohne GPU). Torch kommt deshalb ausdrücklich
  vorher aus dem CPU-Index.

## Platte

Der eigentliche Engpass, nicht das RAM. 16 GB gesamt, davon rund 9 GB frei.
Die vollständigen Maschinendaten stehen in [ERGEBNIS.md](ERGEBNIS.md#3-wie-gemessen-wurde)
und in CLAUDE.md unter „Maschine" — ohne sie sind die Laufzeit- und RAM-Zahlen
nicht einzuordnen.
Ein gescheiterter PaddleOCR-Lauf hat das schon einmal gezeigt: `no space left
on device` beim Entpacken des Images.

Der stille Fresser ist der **Build-Cache**, nicht das Image — er wuchs auf
mehrere GB, während `docker images` harmlos aussah. `docker system df` zeigt
ihn, `docker builder prune -af` räumt ihn weg. Wer zwischen zwei schweren
Kandidaten wechselt, sollte vorher hinsehen:

```bash
docker system df
docker builder prune -af
```

Preis dafür: der nächste Build lädt Pakete und Modelle neu. Das ist der Tausch,
den dieser Host anbietet.
