"""Bewertung: wie viele Artikelzeilen bekommen sauber ihren Preis zugeordnet.

Zwei Zahlen, absichtlich getrennt:

* **Preiszeilen-Treffer** — die Rangfolge. Der Preis muss exakt stimmen und im
  selben y-Band muss Artikeltext stehen. Das ist die Frage, an der die
  Engine-Wahl hängt.
* **Namensähnlichkeit** — nur Diagnose. Sie geht **nicht** in die Rangfolge
  ein, weil das Wörterbuch mit Fuzzy-Lookup Verleser ohnehin abfängt: eine
  Engine, die ``BADEJUNCE SCH`` liest, ist hier nicht schlechter als eine, die
  ``BADEJUNGE SCHB.`` liest, solange der Preis daneben stimmt.

Der Zeilengrupperer unten ist absichtlich dumm und für alle Engines derselbe.
Er ist Messinstrument, kein Produkt-Parser — sobald er engine-spezifisch
nachgebessert wird, misst der Bake-off den Grupperer.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

from app.ocr.base import OCRPage, OCRWord

# Die App-eigene Normalisierung, nicht nachgebaut. CLAUDE.md ist da eindeutig:
# wer an einer zweiten Stelle normalisiert, vergleicht am Ende Äpfel mit Birnen.
from app.services.aliases import normalize

# Preis auf einem deutschen Bon: ein bis vier Vorkommastellen, Komma oder Punkt,
# genau zwei Nachkommastellen. Die Lookarounds halten Mengenangaben draußen —
# "1,448 kg" darf nicht als 1,44 durchgehen.
#
# Bewusst ohne Tausenderpunkt: auf keinem der drei Bons kommt einer vor, und die
# Regel "1.234,56" korrekt von "1.23" zu trennen kostet mehr Sonderfälle, als
# sie hier einbringt. Kommt ein vierstelliger Betrag dazu, muss das nach.
_PRICE = re.compile(r"(?<![\d,.])(\d{1,4})[.,](\d{2})(?![\d])")

_ALPHA = re.compile(r"[A-Za-zÀ-ÿ]{2,}")

# Wie weit zwei Wörter in y auseinanderliegen dürfen und trotzdem dieselbe Zeile
# sind, als Vielfaches der medianen Worthöhe. 0.6 heißt grob: die Mittellinien
# müssen sich innerhalb einer halben Zeilenhöhe treffen.
ROW_TOLERANCE = 0.6


@dataclass(frozen=True, slots=True)
class GroundTruthLine:
    raw_name: str
    price_cents: int


@dataclass(frozen=True, slots=True)
class GroundTruth:
    sha256: str
    merchant: str
    total_cents: int
    lines: tuple[GroundTruthLine, ...]
    unpriced_rows: tuple[str, ...]

    def check_sum(self) -> None:
        """Die Selbstprüfung, die diese Ground Truth billig macht.

        Die Summe der Positionen muss ``total_cents`` ergeben. Ein Tippfehler in
        der Transkription fällt hier auf und nicht erst als stiller Punktabzug
        für jede Engine gleichermaßen.

        ``total_cents`` ist die Summe der **gedruckten** Beträge, nicht der
        Buchungsbetrag. Auf Bons ohne Gutschrift ist das dasselbe wie die
        gedruckte SUMME; sobald eine Pfandrückgabe dabei ist, nicht mehr — dort
        stehen beide Zahlen um das Doppelte der Gutschrift auseinander, und
        beide sind richtig. Die zweite Klammer, ``sum(signiert) ==
        transaction.amount_cents``, zieht der Buchungs-Endpunkt; für Dateien aus
        ``export_groundtruth.py`` ist sie beim Export geprüft worden.
        """
        s = sum(line.price_cents for line in self.lines)
        if s != self.total_cents:
            raise ValueError(
                f"{self.merchant} ({self.sha256[:12]}…): Positionen ergeben {s}, "
                f"gedruckt sind {self.total_cents}"
            )


def load_groundtruth(directory: Path) -> list[GroundTruth]:
    out: list[GroundTruth] = []
    for path in sorted(directory.glob("*.json")):
        d = json.loads(path.read_text(encoding="utf-8"))
        gt = GroundTruth(
            sha256=d["sha256"],
            merchant=d["merchant"],
            total_cents=int(d["total_cents"]),
            lines=tuple(
                GroundTruthLine(raw_name=x["raw_name"], price_cents=int(x["price_cents"]))
                for x in d["lines"]
            ),
            unpriced_rows=tuple(d.get("unpriced_rows", ())),
        )
        gt.check_sum()
        out.append(gt)
    return out


@dataclass
class Row:
    """Eine visuelle Zeile: alles, was auf derselben Höhe steht."""

    words: list[OCRWord] = field(default_factory=list)

    @property
    def mean_y(self) -> float:
        return sum(w.center_y for w in self.words) / len(self.words)

    @property
    def text(self) -> str:
        # Nach x sortiert, nicht in Engine-Reihenfolge: bei mehrspaltigen Bons
        # liefern manche Detektoren die Preisspalte als eigenen Block, also
        # zeitlich vor dem Artikelnamen derselben Zeile.
        return " ".join(w.text for w in sorted(self.words, key=lambda w: w.bbox[0]))

    @property
    def price_cents(self) -> set[int]:
        return {int(m.group(1)) * 100 + int(m.group(2)) for m in _PRICE.finditer(self.text)}

    @property
    def name_text(self) -> str:
        """Zeilentext ohne die Preis-Token — das, was der Artikelname sein soll."""
        return _PRICE.sub(" ", self.text)

    @property
    def has_alpha(self) -> bool:
        return bool(_ALPHA.search(self.name_text))


def group_rows(words: tuple[OCRWord, ...], tolerance: float = ROW_TOLERANCE) -> list[Row]:
    """Wörter nach visueller Zeile bündeln.

    Funktioniert für beide Stückelungen: liefert eine Engine bereits ganze
    Zeilen, landet je ein Kasten pro Zeile in einer eigenen ``Row`` und der
    Rest ist ein No-op.
    """
    usable = [w for w in words if w.text.strip()]
    if not usable:
        return []

    heights = sorted(w.height for w in usable)
    median_h = heights[len(heights) // 2]
    # Untergrenze 1 px: bei einer Engine, die aus irgendeinem Grund entartete
    # Kästen mit Höhe 0 liefert, wäre die Toleranz sonst 0 und jedes Wort eine
    # eigene Zeile — der Grupperer würde stumm nichts tun.
    tol = max(tolerance * median_h, 1.0)

    rows: list[Row] = []
    for word in sorted(usable, key=lambda w: w.center_y):
        # Nur die zuletzt geöffnete Zeile ist Kandidat, weil aufsteigend nach y
        # iteriert wird. Gegen alle offenen Zeilen zu prüfen würde bei schiefen
        # Bons weit auseinanderliegende Zeilen zusammenziehen.
        if rows and abs(word.center_y - rows[-1].mean_y) <= tol:
            rows[-1].words.append(word)
        else:
            rows.append(Row([word]))
    return rows


def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, normalize(a), normalize(b)).ratio()


@dataclass(frozen=True, slots=True)
class Match:
    gt_line: GroundTruthLine
    row_text: str | None
    name_ratio: float


@dataclass(frozen=True, slots=True)
class Score:
    sha256: str
    merchant: str
    matches: tuple[Match, ...]

    @property
    def hits(self) -> int:
        return sum(1 for m in self.matches if m.row_text is not None)

    @property
    def total(self) -> int:
        return len(self.matches)

    @property
    def mean_name_ratio(self) -> float:
        found = [m.name_ratio for m in self.matches if m.row_text is not None]
        return sum(found) / len(found) if found else 0.0


def score_page(page: OCRPage, gt: GroundTruth) -> Score:
    """Ein Erkennungsergebnis gegen die Ground Truth eines Bons.

    Jede erkannte Zeile darf höchstens eine Position bedienen. Ohne das würde
    ein einziges gut gelesenes ``0,39`` alle vier MUELLER-FROOP-Positionen des
    EDEKA-Bons abdecken und die Engine bekäme Punkte für Zeilen, die sie nie
    gefunden hat.
    """
    rows = group_rows(page.words)
    used: set[int] = set()
    matches: list[Match] = []

    for line in gt.lines:
        best_idx: int | None = None
        best_ratio = -1.0
        for i, row in enumerate(rows):
            if i in used or line.price_cents not in row.price_cents or not row.has_alpha:
                continue
            # Unter mehreren Zeilen mit demselben Betrag die namensähnlichste
            # nehmen. Das hält die Mengenzeile ("12 Stk x 0,39") von der
            # Artikelzeile fern, wenn beide denselben Betrag tragen.
            ratio = similarity(line.raw_name, row.name_text)
            if ratio > best_ratio:
                best_idx, best_ratio = i, ratio

        if best_idx is None:
            matches.append(Match(gt_line=line, row_text=None, name_ratio=0.0))
        else:
            used.add(best_idx)
            matches.append(
                Match(gt_line=line, row_text=rows[best_idx].text.strip(), name_ratio=best_ratio)
            )

    return Score(sha256=gt.sha256, merchant=gt.merchant, matches=tuple(matches))
