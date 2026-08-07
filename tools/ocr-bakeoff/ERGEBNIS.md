# OCR-Engine: Messung und Entscheidung

**Stand 2026-08-07 — Grundlage: 7 Bons, 50 Artikelzeilen mit Preis.**
Gewählt: **docTR**. Die Begründung und ihre Grenzen stehen unten.

> Erste Messung lief über 3 Bons (19 Zeilen). Vier gezielt schlechte Belege
> kamen dazu, weil die drei ersten die Engines kaum getrennt hatten. Was sich
> dadurch geändert hat, steht in Abschnitt 7.

---

## 1. Die Frage und das Maß

Gemessen wird **nicht** Zeichengenauigkeit. Ein verlesenes `BADEJUNCE SCH`
fängt das Wörterbuch mit seinem Fuzzy-Lookup ohnehin ab (siehe CLAUDE.md), eine
falsch zugeordnete Zahl dagegen wird zur falschen Buchung.

Das Maß ist deshalb:

> **Wie viele Artikelzeilen bekommen sauber ihren Preis zugeordnet?**

Ein Treffer heißt: der Preis wurde exakt erkannt *und* im selben y-Band steht
Artikeltext. Nenner sind 50 von Hand transkribierte Preiszeilen, jede
Transkription gegen einen gedruckten Betrag gegengerechnet.

Daneben laufen vier Betriebsgrößen mit: Installationsgröße, RAM-Spitze,
Kaltstart, Laufzeit pro Bild.

---

## 2. Ergebnis

| Engine        | Preiszeilen  | über Konfidenz | Namensähnl. | Image   | RAM-Spitze | Kaltstart | ms/Bild |
| ------------- | ------------ | -------------- | ----------- | ------- | ---------- | --------- | ------- |
| **docTR**     | **48/50** 96 % | 48/50        | 0,79        | 2500 MB | 1958 MB    | 8,3 s     | 2258    |
| PaddleOCR     | 42/50 84 %   | 25/50          | 0,76        | 2620 MB | 1609 MB    | 4,8 s     | 1843    |
| RapidOCR      | 41/50 82 %   | 20/50          | 0,83        | 965 MB  | 797 MB     | 2,2 s     | 2468    |
| Tesseract     | 30/50 60 %   | 30/50          | 0,57        | 392 MB  | 84 MB      | 2,1 s     | 1624    |

Namensähnlichkeit ist **nur Diagnose** und geht nicht in die Rangfolge ein.
Die Spalte „über Konfidenz" erklärt Abschnitt 4.

### Aufgeschlüsselt nach Bon

| Engine    | REWE /9 | Lidl /10 | FiveGuys /4 | EDEKA /5 | EDEKA /8 | Netto /8 | EDEKA /6 |
| --------- | ------- | -------- | ----------- | -------- | -------- | -------- | -------- |
| docTR     | **8**   | **9**    | 4           | **5**    | **8**    | **8**    | 6        |
| PaddleOCR | 4       | **9**    | 4           | 4        | 7        | **8**    | 6        |
| RapidOCR  | 4       | 7        | 4           | **5**    | **8**    | 7        | 6        |
| Tesseract | 2       | 7        | 3           | 4        | 5        | 5        | 4        |

Die sieben Bons: drei EDEKA (einer flach und gut, einer in der Hand gehalten und
zerknittert, einer stark verblasst mit Rabattcoupon), ein REWE (stark
zerknittert), ein Netto (mit gedruckten Vorzeichen), ein Lidl (Werbeaufdruck
hinter dem Text, leicht schief), ein Five Guys (kontrastarm, Wasserzeichen).

**docTR ist auf jedem einzelnen Bon ≥ jeder anderen Engine.** Paarweise:

| Vergleich              | Zeilen für docTR | Zeilen gegen docTR | Bons gewonnen / verloren |
| ---------------------- | ---------------- | ------------------ | ------------------------ |
| docTR – RapidOCR       | +7               | 0                  | 3 / 0                    |
| docTR – PaddleOCR      | +6               | 0                  | 3 / 0                    |
| docTR – Tesseract      | +18              | 0                  | 7 / 0                    |

---

## 3. Wie gemessen wurde

### Messumgebung

Ohne diese Zahlen sind Laufzeit, Kaltstart und RAM-Spitze aus Abschnitt 2 nicht
einzuordnen — sie gelten für **diese** Maschine, nicht allgemein.

| | |
| --- | --- |
| Host | Proxmox VE |
| CPU | Intel Core i3-9100 @ 3,60 GHz — **4 Kerne, 4 Threads** (kein SMT), 6 MiB L3 |
| Befehlssätze | `sse4_2`, `avx`, `avx2`, `fma` — **kein AVX-512** |
| GPU | **keine** |
| Host-RAM | 16 GB |
| LXC | VMID 204, `finance-tracker`, Debian 12 (bookworm) |
| LXC-RAM | **5120 MB** + 2048 MB Swap |
| LXC-Kerne | **4**, ungedrosselt (`cpu.max = max`) |
| LXC-Platte | 16 GB (`/dev/mapper/pve-vm--204--disk--0`) |
| Kernel | 6.17.13-2-pve (vom Host geteilt, LXC hat keinen eigenen) |
| Docker | 29.7.1, Compose v5.4.0 |
| Storage-Treiber | `overlayfs` über den **containerd-Snapshotter** |
| System-Python | 3.11.2 (die App läuft auf 3.12 im Container) |

Was daraus folgt und beim Lesen der Zahlen zählt:

- **Keine GPU.** Torch muss aus dem CPU-Index kommen; die CUDA-Wheels von PyPI
  wären rund 2 GB toter Ballast. Alle Laufzeiten sind reine CPU-Zeiten.
- **Vier echte Kerne ohne SMT**, geteilt mit Postgres und der API. Die Messungen
  liefen auf dem **laufenden Stack**, nicht auf einer leeren Maschine — das ist
  realistischer, macht die ms-Werte aber zu Obergrenzen mit etwas Rauschen.
- **AVX-512 fehlt, AVX/AVX2 sind da.** Relevant, weil der Segfault von
  `paddlepaddle 2.6.2` beim bloßen `import paddle` damit *nicht* erklärt ist —
  die Standard-Wheels verlangen AVX, und das liegt vor.
- **Der containerd-Snapshotter** ist der Grund, warum
  `docker image inspect --format '{{.Size}}'` zu wenig meldet (613 MB statt
  2,62 GB bei PaddleOCR). `docker images` und `docker system df` sind die
  ehrlichen Quellen; `run.sh` liest die Größe entsprechend.
- **16 GB Platte sind der eigentliche Engpass**, nicht das RAM. Deshalb läuft
  immer nur eine Engine, und `run.sh` räumt Image und Build-Cache danach weg.

### Ablauf

- **Identische Vorverarbeitung** für alle vier: EXIF-Ausrichtung → Graustufen →
  auf 1800 px lange Kante → CLAHE. Kein perspektivischer Warp — die Bons sind
  zerknittert, nicht schief, und ein Vier-Punkt-Warp begradigt keine Falten.
- **Vier Drehwinkel** pro Bon und Engine. Jede bekommt dieselben vier Chancen.
- **Gewertet wird `@0°`**, also die Ausrichtung, die nach der EXIF-Korrektur
  herauskommt. Alle sieben Fotos tragen `Orientation=6`. Die Spalte „über
  Konfidenz" zeigt daneben, was passierte, wenn die Engine die Drehung selbst
  nach ihrer Konfidenz wählen müsste.
- **Ein gemeinsamer, absichtlich dummer Zeilengrupperer** über y-Überlappung,
  Toleranz 0,6 × mediane Worthöhe. Er ist Messinstrument, kein Produkt-Parser:
  sobald er engine-spezifisch nachgebessert würde, misst der Vergleich den
  Grupperer.
- Die Stückelung bleibt frei — Tesseract und docTR liefern Wörter, die
  PP-OCR-Familie ganze Textzeilen.

### Eine bekannte Grenze des Instruments

Von docTRs zwei Fehlstellen ist **eine gar keine Erkennungsschwäche**: auf dem
Lidl-Bon las es `Lachsfilet` mit Konfidenz 0,99 und `5,99` mit Konfidenz 1,00 —
die y-Mitten liegen 37 px auseinander, die Toleranz beträgt dort 34 px. Der
Grupperer hat die beiden um drei Pixel getrennt.

Die Toleranz wurde **nicht** nachgestellt. Das hieße, das Messinstrument auf den
Sieger zu passen. Der Befund gehört stattdessen in die Anforderung an den
späteren Zeilenparser: Lidl druckt die Preisspalte gegenüber den Namen leicht
tiefer, und der Versatz wächst nach unten. Eine feste y-Toleranz reicht dafür
nicht — der Parser braucht eine Schätzung des Spaltenversatzes oder eine
Zuordnung „nächstliegende Namenszeile" statt eines starren Bands.

---

## 4. Der Befund, der nicht in der Trefferzahl steht: Konfidenz

Jede Engine wurde gefragt, welche der vier Drehungen sie für die richtige hält.
Das ist die Frage, die im Betrieb zählt: dort gibt es keine Ground Truth.

| Engine    | Drehung richtig | Konfidenz bei 0° | beste falsche Drehung |
| --------- | --------------- | ---------------- | --------------------- |
| docTR     | **7/7**         | 0,77 – 0,87      | 0,56 – 0,62           |
| Tesseract | **7/7**         | 0,31 – 0,65      | 0,21 – 0,29           |
| PaddleOCR | 4/7             | 0,88 – 0,93      | 0,89 – 0,92           |
| RapidOCR  | **2/7**         | 0,91 – 0,95      | **0,92 – 0,96**       |

Bei RapidOCR **überlappen die Bereiche vollständig**: die höchste Konfidenz auf
einem falsch gedrehten Bild liegt über der niedrigsten auf einem richtigen. Die
Engine ist sich bei Unsinn genauso sicher wie bei Text. Über Konfidenz gewählt
fällt sie von 41/50 auf 20/50, PaddleOCR von 42/50 auf 25/50.

docTR und Tesseract trennen dagegen sauber und mit deutlichem Abstand.

**Das ist mehr als eine Frage der Bildorientierung.** Ohne verwertbares
Konfidenzsignal gibt es später auch keinen Anhaltspunkt dafür, wann ein Beleg
schlecht gelesen wurde und genauer angesehen werden sollte.

---

## 5. Modellverhalten im Einzelnen

### docTR (`db_resnet50` + `crnn_vgg16_bn`, Torch CPU) — gewählt

**Erkennung.** 48/50, auf jedem Bon mindestens so gut wie jede andere Engine.
Verfehlt zwei Zeilen, davon eine nur am Grupperer (siehe oben) — die einzige
echte Fehlstelle ist `KIRSCH GRUETZE` auf dem stark zerknitterten REWE-Bon.

Liefert Wörter statt Zeilen, 732 Kästen über alle sieben Bons. Die Segmentierung
ist sauber: kaum Fragmente, kaum Dopplungen. Kommt mit den schwierigen Fällen
zurecht, an denen die anderen scheitern — der verblasste EDEKA-Bon **8/8
inklusive Rabattcoupon**, der Netto-Bon **8/8 inklusive der beiden Zeilen mit
gedrucktem Minus**.

**Konfidenz.** Wählt die Drehung 7 von 7 Mal richtig, mit klarem Abstand
(0,77–0,87 gegen 0,56–0,62). Siehe Abschnitt 4.

**Schwäche.** Das vortrainierte Erkennungsmodell bringt ein französisches
Zeichenrepertoire mit: `ä`, `ö` und `ß` kann es nicht ausgeben (`Ueltzhofer`
statt `Ueltzhöfer`). Folgenlos für die Rangfolge, weil `normalize()` Umlaute
ohnehin faltet — aber zu wissen, falls jemand die Rohtexte anzeigen will.

**Kosten.** Der schwerste Kandidat: 2,5 GB Image, **1,96 GB RAM-Spitze**, 8,3 s
Kaltstart. Torch bleibt resident.

> Die RAM-Spitze ist über sieben Bons von 1,45 GB auf 1,96 GB gestiegen. Torch
> gibt Speicher nach einem großen Bild nicht sofort zurück; die Spitze wächst
> also mit der Zahl der Bilder pro Prozesslaufzeit, nicht mit dem einzelnen
> Bild. Das `mem_limit` in `docker-compose.prod.yml` wurde deshalb von 2 GB auf
> 3 GB angehoben — bei 2 GB wäre der Dienst irgendwann mitten in einem Beleg
> gestorben.

### PaddleOCR 3.0 (PP-OCR-Modelle, Original-Laufzeit)

**Erkennung.** 42/50. Am nächsten an docTR heran, und auf dem Lidl-Bon
gleichauf (9/10). Bricht dagegen auf dem zerknitterten REWE-Bon ein: 4/9, mit
fünf verfehlten Zeilen in Folge. Schnellster der drei neuronalen Kandidaten
(1843 ms).

**Konfidenz.** 4 von 7 richtig, Bereiche überlappen (0,88–0,93 gegen 0,89–0,92).
Nicht verwertbar.

**Kosten und Reibung.** 2,62 GB Image, also **mehr als docTR bei sechs Zeilen
weniger**. Dazu der mit Abstand aufwendigste Aufbau: `paddlepaddle 2.6.2`
segfaultet auf diesem Host schon bei `import paddle` (unter Python 3.12 wie
3.11, mit `numpy<2` wie mit numpy 2, und nicht mangels AVX); die 3.x-Reihe
braucht zusätzlich `paddlex[ocr]` und besteht auf dem vollen
`opencv-contrib-python` samt `libgl1`.

**Fazit: dominiert.** Größer als docTR, schlechter als docTR, unbrauchbare
Konfidenz.

### RapidOCR (dieselben PP-OCR-Modelle über onnxruntime)

**Erkennung.** 41/50 — praktisch gleichauf mit PaddleOCR im Gesamtergebnis,
**aber nicht Bon für Bon**: Lidl 7 gegen 9, EDEKA-Coupon 8 gegen 7, Netto 7
gegen 8. Gleiche Modelle, andere Vor- und Nachverarbeitung, andere
Einzelergebnisse — die sich zufällig zu fast derselben Summe addieren.

Liefert ganze Textzeilen, nur 345 Kästen über sieben Bons. **Beste
Namensähnlichkeit im Feld** (0,83): was es liest, liest es genau; es findet
weniger.

**Konfidenz.** Der gravierendste Befund der ganzen Messung: 2 von 7 richtig,
Bereiche vollständig überlappend. Siehe Abschnitt 4.

**Kosten.** Der günstigste neuronale Kandidat: 965 MB Image, 797 MB RAM, 2,2 s
Kaltstart. **Die Rückfallposition, falls RAM knapp wird** — dann aber mit
explizitem Orientierungsschritt und ohne brauchbares Qualitätssignal.

### Tesseract 5 (deutsches Modell) — Basislinie

**Erkennung.** 30/50, auf jedem Bon der schlechteste. Erzeugt mit Abstand die
meisten Kästen (1398 über sieben Bons, viermal so viele wie RapidOCR) bei den
wenigsten Treffern — viel davon Fragmente und Fehlleser. Namensähnlichkeit 0,57.

**Konfidenz.** Funktioniert als Drehungswähler, 7 von 7 richtig — die einzige
Eigenschaft, in der Tesseract mit docTR mithält.

**Kosten.** 392 MB, **84 MB RAM**, schnellster Durchlauf. Rechtfertigt genau
seine Rolle: als Maßstab dafür, ob die schweren Kandidaten ihr Gewicht wert
sind. Sie sind es — 60 % gegen 96 % ist der Abstand zwischen „jeder zweite Bon
muss von Hand nachgetragen werden" und „einer von zwölf".

---

## 6. Warum docTR

1. **Es verliert keine einzige Zeile.** Gegen RapidOCR +7/−0, gegen PaddleOCR
   +6/−0, gegen Tesseract +18/−0. Auf keinem der sieben Bons ist es schlechter.
2. **Der Vorsprung verteilt sich jetzt auf drei verschiedene Bons** (REWE, Lidl,
   Netto), nicht mehr auf einen einzigen wie bei der ersten Messung. Das ist der
   qualitative Unterschied zur alten Datenlage.
3. **Seine Konfidenz ist verwertbar** — 7/7 bei der Drehungswahl, mit klarem
   Abstand. Das trägt die Rückfallebene für Bilder ohne EXIF-Tag und ist der
   einzige Kandidat für ein späteres „diesen Beleg genauer ansehen".
4. **PaddleOCR ist strikt dominiert** (größer *und* schlechter), RapidOCR kostet
   sieben Zeilen und die Konfidenz.
5. **Der Irrtum bliebe billig.** Die Engine steht hinter einem HTTP-Vertrag; ein
   Wechsel ist ein anderer Container, keine Codeänderung.

**Statistisch:** paarweise gegen RapidOCR 7 abweichende Zeilen, alle zugunsten
von docTR — McNemar-exakt p ≈ 0,016, wenn man Zeilen als unabhängig behandelt.
Auf Bonebene sind es 3 Siege zu 0 Niederlagen bei 4 Unentschieden, Vorzeichentest
p = 0,25. Die Wahrheit liegt dazwischen: Zeilen eines Bons hängen zusammen, aber
die Siege verteilen sich über drei unabhängige Belege.

---

## 7. Was die vier zusätzlichen Bons geändert haben

Die erste Messung lief über 3 Bons. Dass sie nicht reichte, war der Grund für
den Nachschlag — und der Vergleich zeigt, wie schmal die alte Grundlage war:

| | 3 Bons (19 Zeilen) | 7 Bons (50 Zeilen) |
| --- | --- | --- |
| docTR | 18/19 = 95 % | 48/50 = 96 % |
| PaddleOCR | 14/19 = 74 % | 42/50 = 84 % |
| RapidOCR | 14/19 = 74 % | 41/50 = 82 % |
| Tesseract | 9/19 = 47 % | 30/50 = 60 % |

**Drei Aussagen von damals mussten korrigiert werden:**

- *„Der gesamte Vorsprung kommt von einem Bon."* Galt für die drei ersten. Jetzt
  verteilt er sich auf drei Bons — die Entscheidung ruht nicht mehr auf einem
  einzigen Beleg.
- *„PaddleOCR und RapidOCR treffen Bon für Bon identisch, also liegt der
  Unterschied an den Modellen, nicht an der Laufzeit."* **Falsch.** Auf den
  ersten drei Bons war die Übereinstimmung Zufall der kleinen Stichprobe. Über
  sieben Bons weichen sie auf dreien voneinander ab und addieren sich nur
  zufällig zu fast derselben Summe. Vor- und Nachverarbeitung unterscheiden
  sich also sehr wohl.
- *„RapidOCR ist der günstige Kandidat mit vergleichbarer Erkennung."* Der
  Abstand ist gewachsen, nicht geschrumpft — und die Konfidenzschwäche zeigte
  sich über sieben Bons noch klarer (2/7 statt 1/3 richtig).

**Und ein inhaltlicher Fund, der nichts mit OCR zu tun hat:** der Netto-Bon
**druckt Vorzeichen** (`Rabatt 30%  -1,05`, `EW-Leergut 19%  -0,25`). CLAUDE.md
stand „Vorzeichen kommen nicht vom Bon. Dort steht alles ohne." Das gilt für
EDEKA, REWE, Lidl und Five Guys, aber nicht allgemein. Der Abschnitt ist
korrigiert.

---

## 8. Was diese Zahlen nicht sagen

- **Sieben Bons.** Besser als drei, aber die trennende Einheit ist der Bon, nicht
  die Zeile. Auf Bonebene sind es 3 Siege bei 4 Unentschieden.
- **Die Auswahl ist nicht repräsentativ**, sondern was da war: fünfmal Supermarkt
  in Heilbronn, ein Burgerladen, alle mit demselben Telefon fotografiert.
- **Kein einziger Bon mit stark verblasstem, altem Thermodruck**, bei dem die
  Schrift fast verschwunden ist — die häufigste Alterungsform.
- **Kein Bon mit mehr als zehn Positionen.** Lange Einkäufe mit 30 Zeilen sind
  ungetestet, und dort skaliert der Zeilengrupperer möglicherweise anders.
- Der **Schwellwert 0,70** für die Drehungs-Rückfallebene passt zu den
  gemessenen 0,77–0,87 gegen 0,56–0,62, hat aber nur sieben Belege unter sich.

## 9. Nachmessen

Das Messgerüst bleibt lauffähig, und `./run.sh doctr` baut **den echten
Produktions-Service** aus `../../ocr` — es gibt keine zweite docTR-Definition,
die driften könnte.

Die Ground Truth wächst im Betrieb von selbst: wer auf der Prüfseite bestätigt,
hat die Positionen von Hand eingetippt und gegen den Endbetrag geprüft.

```bash
docker compose exec -u root api python tools/ocr-bakeoff/export_groundtruth.py
cd tools/ocr-bakeoff && ./run.sh doctr && python3 compare.py
```

Am meisten bringen weiterhin **schlechte** Belege — verblasst, zerknittert,
schlecht beleuchtet, schräg, und vor allem **lang**. Gut fotografierte Bons mit
wenigen Positionen trennen die drei neuronalen Kandidaten nicht mehr.
