"""Zeilenparser: aus ``ocr_raw`` werden Positionsvorschläge.

Die Engine liefert Wörter mit Ort, nicht Zeilen. Hier entsteht daraus, was auf
der Prüfseite in der Tabelle steht: Bezeichnung, Betrag, Menge — und ein
Vorschlag für das Gutschrift-Häkchen.

Warum das Modul in ``app/services/`` liegt und nicht in ``app/ocr/``:
``tools/ocr-bakeoff/harness/metric.py`` importiert aus ``app/ocr/base.py``.
Läge der Parser daneben, wäre er einen Import vom Messgerüst entfernt — und
sobald der Bake-off ihn benutzt, misst er den Parser statt der Engine. Die
Distanz ist hier die Schutzmaßnahme, nicht bloß Ordnung.

Nichts hiervon wird gespeichert. ``ocr_raw`` bleibt dauerhaft, die Ableitung
ist also jederzeit reproduzierbar; ein gespeichertes Ergebnis wäre dagegen ein
dritter Zustand zwischen „nichts" und „Buchung" — genau der, den der Entwurf im
``localStorage`` bewusst vermeidet — und müsste bei jeder Parser-Verbesserung
ungültig gemacht werden.

Alle Zahlen und Beobachtungen unten stammen aus den echten Bons unter
``tools/ocr-bakeoff/groundtruth/``.
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass, replace
from decimal import Decimal
from difflib import SequenceMatcher

from app.ocr.base import OCRPage, OCRWord

# --------------------------------------------------------------------------
# Geometrie
# --------------------------------------------------------------------------

# Wie weit zwei Wörter in y auseinanderliegen dürfen und trotzdem dieselbe
# Zeile sind, als Vielfaches der medianen Worthöhe.
ROW_TOLERANCE = 0.6

# Grenze für die geschätzte Schräglage. Die Vorverarbeitung dreht bereits um
# Vielfache von 90° (EXIF bzw. Konfidenzprobe); was hier übrig bleibt, ist die
# Handhaltung beim Fotografieren. Gemessen auf den fünf Bons mit ocr_raw:
# −0,95° bis +2,11°.
SLOPE_LIMIT_DEG = 6.0
SLOPE_STEPS = 241

# Ein Wortpaar trägt nur dann Winkelinformation, wenn es weit genug in x
# auseinanderliegt — bei eng benachbarten Wörtern überwiegt der Versatz durch
# Ober- und Unterlängen die Neigung um ein Vielfaches.
PAIR_MIN_DX = 4.0
# Wie genau ein Paar zur Kandidatenneigung passen muss, um mitzuzählen.
PAIR_TOLERANCE = 0.22
# Der entscheidende Filter. Ohne ihn findet die Konsenssuche eine zweite,
# genauso konsistente Lösung: Artikelname aus Zeile i zusammen mit dem Preis
# aus Zeile i+1. Die ist bei regelmäßigem Zeilenabstand exakt so gut belegt wie
# die richtige (auf acb80982 gemessen: −4,36° statt −1,00°, danach saßen alle
# Preise eine Zeile zu tief). Wörter derselben Zeile überlappen sich vertikal,
# Wörter benachbarter Zeilen nicht — das schließt die Fehllösung strukturell
# aus, nicht über eine Schwelle.
PAIR_MIN_OVERLAP = 0.2


def _center_x(word: OCRWord) -> float:
    x0, _, x1, _ = word.bbox
    return (x0 + x1) / 2


def _median_height(words: list[OCRWord]) -> float:
    heights = sorted(w.height for w in words)
    # Untergrenze 1 px: bei entarteten Kästen der Höhe 0 wäre jede Toleranz 0
    # und der Grupperer täte stumm nichts.
    return max(heights[len(heights) // 2], 1.0)


def estimate_slope(words: list[OCRWord]) -> float:
    """Schätzt die Schräglage als Steigung ``dy/dx``.

    Konsensverfahren: jedes weit auseinanderliegende, vertikal überlappende
    Wortpaar stimmt für die Neigungen ab, bei denen es auf einer Geraden läge.
    Die Neigung mit den meisten Stimmen gewinnt.

    Bei Gleichstand bleibt es bei 0 — im Zweifel wird nicht gedreht. Das ist
    kein Detail: ein zu Unrecht gedrehter Bon ordnet *jede* Zeile falsch zu,
    während eine unterlassene Drehung nur die Zeilen kostet, die ohnehin
    grenzwertig lagen.
    """
    usable = [w for w in words if w.text.strip()]
    if len(usable) < 2:
        return 0.0

    median_h = _median_height(usable)
    min_dx = PAIR_MIN_DX * median_h
    tol = PAIR_TOLERANCE * median_h

    pairs: list[tuple[float, float]] = []
    for i, a in enumerate(usable):
        ax0, ay0, ax1, ay1 = a.bbox
        for b in usable[i + 1 :]:
            bx0, by0, bx1, by1 = b.bbox
            dx = _center_x(b) - _center_x(a)
            if abs(dx) < min_dx:
                continue
            overlap = min(ay1, by1) - max(ay0, by0)
            if overlap < PAIR_MIN_OVERLAP * min(ay1 - ay0, by1 - by0):
                continue
            dy = b.center_y - a.center_y
            if dx < 0:
                dx, dy = -dx, -dy
            pairs.append((dx, dy))

    if len(pairs) < 10:
        return 0.0

    limit = math.tan(math.radians(SLOPE_LIMIT_DEG))
    votes_at_zero = sum(1 for _, dy in pairs if abs(dy) <= tol)

    best_votes = votes_at_zero
    winners: list[float] = []
    for step in range(SLOPE_STEPS):
        slope = -limit + 2 * limit * step / (SLOPE_STEPS - 1)
        votes = sum(1 for dx, dy in pairs if abs(dy - slope * dx) <= tol)
        if votes > best_votes:
            best_votes, winners = votes, [slope]
        elif votes == best_votes:
            winners.append(slope)

    # Gleichstand mit „gar nicht drehen" heißt: nicht drehen.
    if votes_at_zero == best_votes or not winners:
        return 0.0

    # Die Toleranz macht aus dem Optimum ein Plateau: alle Neigungen, die sich
    # um weniger als tol/dx unterscheiden, sammeln dieselben Paare ein. Dessen
    # Mitte ist die Schätzung — die erste Fundstelle zu nehmen hieße, immer die
    # untere Kante zu wählen, und das ist ein Fehler in fester Richtung.
    winners.sort()
    return winners[len(winners) // 2]


# --------------------------------------------------------------------------
# Preise, Mengen, Zeilen
# --------------------------------------------------------------------------

# Preis auf einem deutschen Bon: ein bis vier Vorkommastellen, Komma oder
# Punkt, genau zwei Nachkommastellen — Thermodrucker setzen beides.
#
# Der Lookbehind hält Mengenangaben draußen ("1,448 kg" darf nicht als 1,44
# durchgehen), der Lookahead ebenso ("0,754" ist kein 0,75). Das optionale
# Minus steht *innerhalb* des Lookbehinds, damit "-1,05" als Ganzes greift.
#
# Bewusst ohne Tausenderpunkt: auf keinem der sieben Bons kommt einer vor, und
# "1.234,56" sauber von "1.23" zu trennen kostet mehr Sonderfälle, als es hier
# einbringt. Kommt ein vierstelliger Betrag dazu, muss das nach.
_PRICE = re.compile(r"(?<![\d,.])(-?)(\d{1,4})[.,](\d{2})(?![\d])")

# Eine Menge: bis zu drei Nachkommastellen (0,375 kg), sonst ganzzahlig.
_QUANTITY = re.compile(r"(?<![\d,.])(\d{1,4}(?:[.,]\d{1,3})?)(?![\d])")

# Mal-Zeichen zwischen Menge und Einzelpreis. docTR liest das "x" auf
# Thermopapier je nach Bon als "x", "X", "%" oder "*" — alle vier kommen in den
# Ground-Truth-Bons vor.
_MULTIPLIER = re.compile(r"[xX×%*]")

# Buchstabenketten, aus denen eine Mengenzeile bestehen darf. Alles andere
# macht sie zu einer Artikelzeile.
_UNIT_WORDS = frozenset(
    {"KG", "G", "L", "ML", "STK", "ST", "STUECK", "STCK", "EUR", "X", "PKG", "PACK", "PK"}
)
_LETTERS = re.compile(r"[A-Za-zÀ-ÿ]+")

_WHITESPACE = re.compile(r"\s+")

# Ab wann eine Bezeichnung auf der Prüfseite als „unsicher gelesen" markiert
# wird. Gemessen, nicht geschätzt: 37 Positionen aus den fünf Bons mit
# ``ocr_raw``, jede von Hand gegen den gedruckten Text gelabelt (16 verlesen,
# 21 korrekt), Kriterium ist ``ParsedLine.name_conf``.
#
#   Schwelle   erkannt   Fehlalarm   rot auf sauberen Bons
#     0.60      8/16       0/21              0
#     0.70     10/16       2/21              0
#   * 0.75     12/16       2/21              0
#     0.80     14/16       3/21              1
#     0.85     16/16       4/21              1
#
# 0.75 schlägt 0.70 klar — zwei Treffer mehr bei identischer Fehlalarmzahl.
# Nach oben ist bei 0.75 Schluss, und zwar nicht wegen der Trefferquote,
# sondern wegen der letzten Spalte: ab 0.80 bekommt ein fehlerfrei gelesener
# Bon (der Müller-Bon, ``PFAND`` bei 0.75) einen roten Kasten. Eine Markierung,
# die auch auf sauberen Belegen aufleuchtet, wird nach drei Belegen ignoriert —
# dann hat sie negativen Wert, weil sie die echten Fälle mit verdeckt.
#
# Was die Schwelle **nicht** leistet: sie findet niedrige Konfidenz, nicht
# Fehler. ``Volikombrotche`` (0,73) rutscht knapp rein, ``GroBe`` statt „Große"
# (0,83) bleibt unmarkiert — docTR ist sich dort schlicht sicher und irrt sich
# trotzdem. Die Markierung ersetzt das Drüberschauen nicht, sie priorisiert es.
NAME_CONF_THRESHOLD = 0.75

# Zeilen, die nie eine Position sind, egal was rechts daneben steht.
#
# Verglichen wird das **erste Wort**, und zwar auf Gleichheit. Ein
# ``startswith`` über den ganzen Namen wäre hier ein stiller Datenverlust:
# "BON" verschluckte "BONBONS", "BAR" verschluckte "Barilla Fusilli" — beides
# steht so oder so ähnlich auf den Bons hier.
_NON_ITEM_WORDS = frozenset(
    {"POSTEN", "NUMMER", "COUPON", "KUNDENNR", "BON", "BONNR", "BEDIENUNG", "TSE"}
)

# Zahlungszeilen. Sie tragen den Belegbetrag ein zweites Mal und stehen je nach
# Händler **vor** der letzten Summenzeile — Lidl druckt "zu zahlen 20,82",
# darunter "Kreditkarte 20,82", und erst weiter unten nochmal "Summe" in der
# MwSt-Tabelle. Zählte man sie als Position mit, verdoppelte sich der Beleg.
_PAYMENT_WORDS = frozenset(
    {
        "KREDITKARTE",
        "KARTENZAHLUNG",
        "GIROCARD",
        "VISA",
        "MASTERCARD",
        "MAESTRO",
        "AMEX",
        "EC",
        "LASTSCHRIFT",
        "KONTAKTLOS",
        "PAYPAL",
        "BAR",
        "BARZAHLUNG",
        "RUECKGELD",
        "GEGEBEN",
    }
)

# Die Zeile einer MwSt-Tabelle: "A 7% 8,85 0,62 9,47". Bei Lidl steht sie
# **über** der letzten Summenzeile und trägt drei Beträge — als Position
# gezählt kippt sie jede Summenprobe.
_TAX_ROW = re.compile(r"^[A-Z]\s?\d{1,2}\s?%")

# Wie die Endsumme je nach Händler heißt. Absichtlich ohne "NETTO" und
# "BRUTTO": beide stehen auf jedem Bon als Spaltenüberschrift der MwSt-Tabelle,
# und "Netto" ist obendrein ein Händlername.
_TOTAL_KEYWORDS = (
    "ZU ZAHLEN",
    "IM HAUS SUMME",
    "GESAMTSUMME",
    "GESAMTBETRAG",
    "SUMME",
    "GESAMT",
    "TOTAL",
)


# Einmal gebaut statt bei jedem Aufruf: _fold() läuft mehrfach pro Zeile.
_FOLD_TABLE = str.maketrans({"Ä": "AE", "Ö": "OE", "Ü": "UE", "ß": "SS"})


def _fold(text: str) -> str:
    """Vergleichsform für Schlüsselwörter — nicht die Wörterbuch-Normalisierung.

    ``app/services/aliases.py:normalize()`` ist der Schlüssel, unter dem
    Einträge geschrieben und gesucht werden, und bleibt die einzige Stelle
    dafür. Hier geht es nur darum, "SUMME" und "Summe," als dasselbe Wort zu
    erkennen; das darf und muss getrennt bleiben.
    """
    folded = unicodedata.normalize("NFKC", text).upper()
    folded = folded.translate(_FOLD_TABLE)
    return _WHITESPACE.sub(" ", folded).strip()


@dataclass(frozen=True, slots=True)
class PriceToken:
    """Ein Betrag samt dem Wort, das ihn getragen hat."""

    cents: int
    # Ein gedrucktes Minus. Nur aussagekräftig, wenn es im **selben** Token
    # steht wie der Betrag: Lidl streut einzelne Bindestriche als eigene Wörter
    # über den Bon (auf 1f10cc48 einer 190 px links von "5,99"), die mit dem
    # Vorzeichen nichts zu tun haben.
    negative: bool
    x0: float


@dataclass(slots=True)
class Row:
    """Eine visuelle Zeile: alles, was nach der Entzerrung auf gleicher Höhe steht."""

    words: list[OCRWord]
    key: float

    @property
    def ordered(self) -> list[OCRWord]:
        # Nach x, nicht in Engine-Reihenfolge: manche Detektoren liefern die
        # Preisspalte als eigenen Block, also zeitlich vor dem Artikelnamen.
        return sorted(self.words, key=lambda w: w.bbox[0])

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.ordered)

    @property
    def prices(self) -> list[PriceToken]:
        out: list[PriceToken] = []
        for word in self.ordered:
            for match in _PRICE.finditer(word.text):
                out.append(
                    PriceToken(
                        cents=int(match.group(2)) * 100 + int(match.group(3)),
                        negative=match.group(1) == "-",
                        x0=word.bbox[0],
                    )
                )
        return out

    @property
    def name_words(self) -> list[OCRWord]:
        """Die Wörter **links** vom ersten Betrag.

        Nicht „Zeilenwörter ohne die Preis-Token". Rechts vom Betrag steht die
        Steuerklasse (``A``, ``B``, ``*B``, ``AW``), und die gehört nicht in
        den Namen — sie würde als Teil des Wörterbuchschlüssels dafür sorgen,
        dass derselbe Artikel bei anderer Steuerklasse nicht mehr gefunden
        wird. Die Trennung über die Position ist strukturell und braucht keine
        Liste bekannter Marker.
        """
        prices = self.prices
        if not prices:
            return self.ordered
        cut = prices[0].x0
        return [w for w in self.ordered if w.bbox[0] < cut]

    @property
    def name(self) -> str:
        """Der Artikeltext, so wie er gedruckt wurde."""
        return _WHITESPACE.sub(" ", " ".join(w.text for w in self.name_words)).strip()

    @property
    def name_conf(self) -> float:
        """Die **schlechteste** Konfidenz unter den Wörtern des Namens.

        Bewusst das Minimum und nicht der Mittelwert: gefragt ist „steckt hier
        ein Verleser drin?", und dafür zählt das schwächste Glied. Auf dem
        EDEKA-Bon steht ``BIO TEEKCOLDAFRE.`` bei einem Mittel von 0,64, aber
        das kaputte Wort selbst liegt auf 0,28 — der Mittelwert verdünnt genau
        das Signal, um das es geht.

        Ohne Wörter (kann bei einer reinen Betragszeile passieren) gilt 1.0:
        „nichts Verdächtiges", nicht „maximal verdächtig". Solche Zeilen werden
        ohnehin nicht zu Positionen.
        """
        words = self.name_words
        return min((w.conf for w in words), default=1.0)

    @property
    def is_quantity_row(self) -> bool:
        """Mengenzeile ohne eigenen Betrag — gehört zur Zeile darüber.

        REWE: ``1,448 kg x 2,29 EUR/kg``. Lidl: ``0,170 kg % 6,90 EUR/kg``.

        Drei Bedingungen, und alle drei werden gebraucht:

        1. Die Zeile beginnt mit einer Ziffer.
        2. Sie enthält ein Mal-Zeichen.
        3. Sie enthält **kein** Wort, das kein Maß ist.

        Ohne (3) wäre die Regel gefährlicher als nützlich: Five Guys druckt
        seine Positionen als ``1x Bacon Cheeseburger  13,50`` — führende
        Ziffer, Mal-Zeichen, und damit wäre jede einzelne Position dieses Bons
        stillschweigend verschwunden. Eine Mengenzeile besteht dagegen nur aus
        Zahlen, Einheiten und dem Mal-Zeichen.
        """
        words = self.ordered
        if not words:
            return False
        if not words[0].text.lstrip("(-*")[:1].isdigit():
            return False
        if not _MULTIPLIER.search(self.text):
            return False
        return all(
            _fold(run) in _UNIT_WORDS for run in _LETTERS.findall(self.text)
        )

    @property
    def total_keyword(self) -> str | None:
        """Das Endsummen-Schlüsselwort dieser Zeile, falls sie eines trägt."""
        folded = _fold(self.name or self.text)
        for keyword in _TOTAL_KEYWORDS:
            if folded.startswith(keyword):
                return keyword
        return None

    @property
    def is_non_item(self) -> bool:
        """Zeile, die auch mit Betrag keine Position ist."""
        folded = _fold(self.name)
        if _TAX_ROW.match(folded):
            return True
        first = folded.split(" ")[0].strip(".,;:!?-") if folded else ""
        return first in _NON_ITEM_WORDS or first in _PAYMENT_WORDS


def group_rows(words: tuple[OCRWord, ...], slope: float) -> list[Row]:
    """Wörter nach visueller Zeile bündeln, auf ``y − slope·x`` entzerrt.

    Entzerrt wird in den Koordinaten, nicht im Bild: ``ocr/preprocess.py``
    bleibt unangetastet, sonst misst der Bake-off etwas anderes als der
    Betrieb — und ein zusätzliches Resampling kostet Bildqualität für nichts.
    """
    usable = [w for w in words if w.text.strip()]
    if not usable:
        return []

    tol = ROW_TOLERANCE * _median_height(usable)
    key = lambda w: w.center_y - slope * _center_x(w)  # noqa: E731

    rows: list[Row] = []
    for word in sorted(usable, key=key):
        # Nur die zuletzt geöffnete Zeile ist Kandidat, weil aufsteigend
        # iteriert wird. Gegen alle offenen Zeilen zu prüfen zöge weit
        # auseinanderliegende Zeilen zusammen.
        if rows and abs(key(word) - rows[-1].key) <= tol:
            rows[-1].words.append(word)
            rows[-1].key = sum(key(w) for w in rows[-1].words) / len(rows[-1].words)
        else:
            rows.append(Row(words=[word], key=key(word)))
    return rows


# --------------------------------------------------------------------------
# Händler
# --------------------------------------------------------------------------

# Nur als Vorbelegung des Feldes und als Scope für den Wörterbuch-Lookup
# gedacht — kein allgemeines Extrahieren von Händlernamen. Links der
# Vergleichsschlüssel, rechts die Schreibweise, die ins Feld soll.
_KNOWN_MERCHANTS: tuple[tuple[str, str], ...] = (
    ("REWE", "REWE"),
    ("EDEKA", "EDEKA"),
    ("LIDL", "Lidl"),
    ("KAUFLAND", "Kaufland"),
    ("ALDI", "ALDI"),
    ("NETTO", "Netto"),
    ("PENNY", "PENNY"),
    ("NORMA", "Norma"),
    ("TEGUT", "tegut"),
    ("ROSSMANN", "Rossmann"),
    ("FIVE GUYS", "Five Guys"),
    ("MCDONALDS", "McDonald's"),
)

# Ab wann ein verlesener Kopf noch als Händler durchgeht. Lidl druckt sein
# Logo so fett, dass docTR auf 1f10cc48 "LDL" liest (Konfidenz 0,59) —
# Ähnlichkeit zu "LIDL" 0,86. Gegenprobe: "NDHKA" (verlesenes EDEKA-Logo auf
# 5995d7cd) liegt bei 0,60 zu "EDEKA" und fällt damit korrekt durch, denn auf
# demselben Bon steht zwei Zeilen tiefer ein sauberes "EDEKA Ueltzhofer".
MERCHANT_SIMILARITY = 0.80


def detect_merchant(header_rows: list[Row]) -> str | None:
    """Händler aus dem Bon-Kopf. Ein Vorschlag, kein Fakt.

    Falsch geraten hieße: der Wörterbuch-Lookup sucht im falschen Scope. Das
    fällt nicht auf, es fehlen nur Treffer. Deshalb die enge Liste und die
    hohe Schwelle — lieber nichts vorschlagen als etwas Falsches.
    """
    for row in header_rows:
        folded = _fold(row.text)
        for key, display in _KNOWN_MERCHANTS:
            if key in folded:
                return display
        for token in folded.split():
            if len(token) < 3:
                continue
            for key, display in _KNOWN_MERCHANTS:
                if " " in key:
                    continue
                if SequenceMatcher(None, token, key).ratio() >= MERCHANT_SIMILARITY:
                    return display
    return None


# --------------------------------------------------------------------------
# Ergebnis
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ParsedLine:
    """Eine vorgeschlagene Belegposition."""

    raw_name: str
    # Der **gedruckte** Betrag, immer positiv. Nicht die signierte
    # Buchungssumme: das Vorzeichen entsteht erst aus ``credit``, und diese
    # Entscheidung trifft der Mensch auf der Prüfseite. Die Trennung ist
    # dieselbe, die dort schon zwischen Eingabefeld und Häkchen besteht.
    total_cents: int
    credit: bool
    qty: Decimal | None
    unit_price_cents: int | None
    position: int
    # Schlechteste Wortkonfidenz im Namen — siehe ``Row.name_conf``. Sagt
    # „hier war sich die Engine unsicher", nicht „hier steht etwas Falsches";
    # die Prüfseite markiert das Feld, sperrt aber nichts.
    name_conf: float = 1.0


@dataclass(frozen=True, slots=True)
class ParsedReceipt:
    merchant: str | None
    # Die gedruckte Endsumme, positiv. ``None``, wenn keine gefunden wurde.
    total_cents: int | None
    # False heißt: die Positionen gehen auf diese Summe nicht auf. Der Wert
    # kommt trotzdem mit — auf 5995d7cd las docTR "1,71" statt "11,71", und
    # dann ist die Differenz auf der Prüfseite die schnellste Fehlermeldung.
    total_confident: bool
    lines: tuple[ParsedLine, ...]
    slope_deg: float


def _quantity_from_row(row: Row) -> tuple[Decimal | None, int | None]:
    """Menge und Einzelpreis aus einer Mengenzeile (``1,448 kg x 2,29 EUR/kg``)."""
    prices = row.prices
    if not prices:
        return None, None
    match = _QUANTITY.search(row.text)
    if match is None:
        return None, None
    try:
        qty = Decimal(match.group(1).replace(",", "."))
    except ArithmeticError:  # pragma: no cover - Regex lässt nur Zahlen durch
        return None, None
    if qty <= 0:
        return None, None
    # Der Einzelpreis ist der erste Betrag der Zeile; ein zweiter wäre
    # allenfalls die Grundpreisangabe und interessiert nicht.
    return qty, prices[0].cents


def _fits(unsigned: list[int], credits: list[bool], total: int) -> tuple[bool, int | None]:
    """Gehen die Positionen auf ``total`` auf?

    Rückgabe ist ``(passt, index_der_zusätzlichen_gutschrift)``.

    Zwei Wege. Erstens direkt, mit den gedruckten Vorzeichen — so rechnet der
    Netto-Bon auf (``Rabatt 30% -1,05`` und ``EW-Leergut 19% -0,25`` tragen ein
    Minus).

    Zweitens über die Signatur aus CLAUDE.md: druckt der Händler keine
    Vorzeichen, ist die Abweichung **genau das Doppelte** der übersehenen
    Gutschrift. Findet sich dafür genau eine passende Position, ist das keine
    Schlüsselwort-Vermutung, sondern Arithmetik — der EDEKA-Coupon-Bon
    (``Summe 14,60``, ``Rabattcoupon 1,40``, ``SUMME 13,20``) löst sich damit
    auf. Bewusst nur **eine** Position: zwei zugleich zu raten wäre
    Kombinatorik ohne Beleg in den Daten.
    """
    signed = sum(-value if credit else value for value, credit in zip(unsigned, credits))
    if signed == total:
        return True, None

    delta = signed - total
    if delta > 0 and delta % 2 == 0:
        wanted = delta // 2
        # Eine Gutschrift, die den ganzen Beleg aufwiegt, gibt es nicht. Ohne
        # diese Schranke „löst" der Zweig eine falsch abgegrenzte Zeilenliste
        # auf, statt sie durchfallen zu lassen: auf dem Lidl-Bon stünde sonst
        # die Zahlungszeile über 20,82 als Gutschrift da und die MwSt-Tabelle
        # ginge als Position durch.
        if wanted < total:
            for index, (value, credit) in enumerate(zip(unsigned, credits)):
                if not credit and value == wanted:
                    return True, index
    return False, None


def parse_page(page: OCRPage) -> ParsedReceipt:
    """Der ganze Beleg: Händler, Endsumme, Positionen."""
    slope = estimate_slope(list(page.words))
    rows = group_rows(page.words, slope)
    slope_deg = math.degrees(math.atan(slope))

    # Kandidaten für die Endsumme, von oben nach unten.
    candidates = [
        (index, row) for index, row in enumerate(rows) if row.total_keyword and row.prices
    ]

    best: tuple[int, int, list[ParsedLine]] | None = None
    fallback: tuple[int, int, list[ParsedLine]] | None = None

    for index, row in candidates:
        # Rechts steht die Endsumme: Lidl druckt in der MwSt-Tabelle
        # "Summe 1,36 19,46 20,82", und nur der letzte Wert ist der Betrag.
        total = row.prices[-1].cents
        lines = _collect_lines(rows[:index])
        if not lines:
            continue

        unsigned = [line.total_cents for line in lines]
        credits = [line.credit for line in lines]
        ok, extra_credit = _fits(unsigned, credits, total)

        if ok:
            if extra_credit is not None:
                lines[extra_credit] = _with_credit(lines[extra_credit])
            # Der **letzte** passende Kandidat gewinnt, nicht der erste: auf
            # acb80982 geht schon die Zwischensumme ("Summe 14,60") auf, und
            # erst die echte Endsumme darunter ("SUMME 13,20") ist gemeint.
            best = (index, total, lines)
        elif fallback is None or index > fallback[0]:
            fallback = (index, total, lines)

    if best is not None:
        _, total, lines = best
        confident = True
    elif fallback is not None:
        _, total, lines = fallback
        confident = False
    else:
        # Keine Endsumme erkannt (etwa ein Bon, dessen Fuß fehlt). Dann sind
        # alle Zeilen Kandidaten und die Summe bleibt offen.
        total, lines, confident = None, _collect_lines(rows), False

    header_end = next(
        (i for i, row in enumerate(rows) if row.prices and not row.is_quantity_row), len(rows)
    )
    merchant = detect_merchant(rows[:header_end])

    return ParsedReceipt(
        merchant=merchant,
        total_cents=total,
        total_confident=confident,
        lines=tuple(lines),
        slope_deg=round(slope_deg, 2),
    )


# replace() statt die Felder von Hand nachzubauen: ein neu hinzugekommenes
# Feld fiele hier sonst stumm auf seinen Default zurück, und zwar genau bei den
# Zeilen, die durch diese Helfer laufen — also den Gutschriften und den
# Mengenzeilen. Das sind die beiden Fälle, die man beim Testen zuletzt ansieht.
def _with_credit(line: ParsedLine) -> ParsedLine:
    return replace(line, credit=True)


def _collect_lines(rows: list[Row]) -> list[ParsedLine]:
    """Aus den Zeilen oberhalb der Endsumme die Positionen herausziehen."""
    lines: list[ParsedLine] = []

    for row in rows:
        prices = row.prices

        if row.is_quantity_row:
            # Mengenzeile: gehört zur Position darüber, ist selbst keine.
            # Kommt sie ohne Vorgänger, war sie eine Kopfzeile mit Zahlen.
            if lines:
                qty, unit = _quantity_from_row(row)
                if qty is not None:
                    lines[-1] = _with_quantity(lines[-1], qty, unit)
            continue

        if not prices or row.total_keyword or row.is_non_item:
            # Ohne Betrag ist es keine Position: Five Guys listet Beilagen
            # ("Salat", "Ketchup") unter dem Burger, und die sind nichts, was
            # gebucht werden könnte.
            continue

        name = row.name.strip()
        if not name:
            # Ein Betrag ohne Text daneben — auf einem Bonfuß häufig, als
            # Position wertlos.
            continue

        # Der rechte Betrag ist die Positionssumme. Steht links davon ein
        # zweiter, ist das der Einzelpreis: Lidl druckt
        # "Vollkornbrötche 0,49 x 2  0,98" in einer Zeile.
        total_token = prices[-1]
        qty: Decimal | None = None
        unit: int | None = None
        if len(prices) >= 2:
            candidate_unit = prices[0].cents
            if candidate_unit and total_token.cents % candidate_unit == 0:
                factor = total_token.cents // candidate_unit
                # Menge 1 trägt keine Information und wäre nur eine zweite
                # Darstellung desselben Betrags.
                if factor >= 2:
                    qty, unit = Decimal(factor), candidate_unit

        lines.append(
            ParsedLine(
                raw_name=name,
                total_cents=total_token.cents,
                # Ein gedrucktes Minus ist der Vorschlag für das Häkchen, mehr
                # nicht — und ein fehlendes Minus bedeutet nichts. Bewusst
                # keine Schlüsselwortliste: derselbe Netto-Bon druckt
                # "Leergut 1,50 EUR EW  1,50" als Belastung und
                # "EW-Leergut 19%  -0,25" als Rückgabe. Ein Wort, zwei
                # Vorzeichen.
                credit=total_token.negative,
                qty=None,
                unit_price_cents=None,
                position=len(lines),
                name_conf=row.name_conf,
            )
        )
        if qty is not None:
            lines[-1] = _with_quantity(lines[-1], qty, unit)

    return lines


def _with_quantity(line: ParsedLine, qty: Decimal, unit: int | None) -> ParsedLine:
    return replace(line, qty=qty, unit_price_cents=unit)


def parse_raw(raw: dict | None) -> ParsedReceipt | None:
    """``attachments.ocr_raw`` → Positionsvorschläge, oder ``None``.

    ``None`` heißt „nichts zu parsen": kein OCR gelaufen (``NoopOCR`` setzt
    ``skipped`` und lässt ``ocr_raw`` leer) oder ein Rohformat, das diese
    Version nicht liest. Beides ist kein Fehler — die App läuft laut CLAUDE.md
    ausdrücklich auch ganz ohne OCR-Dienst weiter.
    """
    if not raw:
        return None
    try:
        page = OCRPage.from_raw(raw)
    except (ValueError, KeyError, TypeError):
        return None
    return parse_page(page)
