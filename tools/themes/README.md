# Themes nachmessen

Die vier Farbwelten aus `app/templates/base.html`. Hier steht das Verfahren,
mit dem sie entstanden sind — nicht als Dokumentation im Nachhinein, sondern
lauffähig, damit eine fünfte Welt denselben Weg gehen kann.

**Nachtblau ist die Referenz.** Seine Ringrampe ist gegen echte Flächen
gemessen (CLAUDE.md, „Warum der Ring einfarbig verläuft"). Die anderen drei
sind daraus abgeleitet: gleiche Helligkeitsfolge, anderer Farbton.

```bash
python3 tools/themes/rampe.py     # Rampen auf neue Farbtöne drehen
python3 tools/themes/palette.py   # alle acht Paletten gegen die Referenz messen
```

`palette.py` gibt 0 zurück, wenn alles besteht. Was es prüft:

| | |
| ------------- | ------------------------------------------------------ |
| absolut       | Textkontraste nach WCAG (`fg`, `muted`, `head-fg`, `curve`) |
| relativ       | Rampe gegen Nachtblau: schwächste Stufe gegen `--bg`, engster Schritt, Abstand zu „Sonstiges" |
| strukturell   | Monotonie der Rampe |

Die relativen Schwellen sind nicht willkürlich gewählt: ein erster Versuch mit
absoluten Wunschwerten ließ **die bestehende Palette durchfallen** — die hellen
Rampenstufen liegen bewusst unter 3:1 gegen die Fläche, weil die Bedeutung an
der Legende hängt und nicht an der Erkennbarkeit der einzelnen Fläche. Wer hier
strengere Zahlen anlegt, verwirft damit zuerst das, was schon funktioniert.

## Die Werte hier sind eine Kopie

`paletten.py` hält dieselben Farben wie `base.html`. Das ist bewusst und
unbequem: das Messgerüst soll ohne Jinja und ohne CSS-Parser laufen. Was die
Kopie zusammenhält, ist `tests/test_themes.py` — es liest die Paletten aus
`base.html` selbst und prüft dieselben Kennzahlen. Wer hier etwas ändert, ohne
es dort nachzuziehen, wird vom Testlauf erwischt.
