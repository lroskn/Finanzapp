"""Die Naht, an der später echtes OCR eingehängt wird.

Hier steht bewusst keine Erkennungslogik. Was hier steht, ist der Vertrag:
eine Engine bekommt eine Datei und liefert Status, Rohergebnis und Modellnamen
zurück. Ob das später ein lokales Tesseract, ein Vision-Modell oder ein
externer Worker ist, ändert nichts am Aufrufer.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from app.models.attachment import OCR_DONE, OCR_SKIPPED

# Aktuelles Format von ``attachments.ocr_raw``. Wird mitgeschrieben, damit ein
# späterer Parser alte Zeilen erkennt, statt sie stumm falsch zu lesen — die
# Bilder sind irgendwann weg, das Extraktionsergebnis bleibt dauerhaft.
OCR_RAW_VERSION = 1


@dataclass(frozen=True, slots=True)
class OCRWord:
    """Ein erkanntes Textstück mit Ort und Konfidenz.

    Die Granularität bleibt der Engine überlassen: Tesseract liefert Wörter,
    die PP-OCR-Familie ganze Textzeilen. Beides ist gültig — der Zeilenparser
    gruppiert über die Geometrie und nicht über die Stückelung, sonst würde er
    den Adapter statt der Erkennung auswerten.
    """

    text: str
    # Vier (x, y)-Punkte in Pixeln des Bildes, das die Engine gesehen hat.
    # Bewusst ein Viereck und kein Rechteck: Detektoren liefern gedrehte
    # Kästen, und der Zeilenwinkel ist genau die Information, die bei einem
    # schief fotografierten Bon gebraucht wird. Die Achsenparallele lässt sich
    # daraus jederzeit ableiten, umgekehrt nicht.
    quad: tuple[tuple[float, float], ...]
    # Immer 0.0–1.0. Engines, die 0–100 liefern, rechnen im Adapter um.
    conf: float

    @property
    def bbox(self) -> tuple[float, float, float, float]:
        """Achsenparalleles Umfassungsrechteck ``(x0, y0, x1, y1)``."""
        xs = [x for x, _ in self.quad]
        ys = [y for _, y in self.quad]
        return min(xs), min(ys), max(xs), max(ys)

    @property
    def center_y(self) -> float:
        y0, y1 = self.bbox[1], self.bbox[3]
        return (y0 + y1) / 2

    @property
    def height(self) -> float:
        return self.bbox[3] - self.bbox[1]

    def to_raw(self) -> dict[str, Any]:
        return {"text": self.text, "quad": [list(p) for p in self.quad], "conf": self.conf}

    @classmethod
    def from_raw(cls, d: dict[str, Any]) -> OCRWord:
        return cls(
            text=d["text"],
            quad=tuple((float(p[0]), float(p[1])) for p in d["quad"]),
            conf=float(d["conf"]),
        )


@dataclass(frozen=True, slots=True)
class OCRPage:
    """Das vollständige Erkennungsergebnis eines Belegbildes.

    ``width``/``height`` gehören dazu, weil die Koordinaten in ``words`` sich
    auf das **vorverarbeitete** Bild beziehen (skaliert, gedreht) und ohne
    Bezugsrahmen nicht interpretierbar wären.
    """

    words: tuple[OCRWord, ...]
    width: int
    height: int
    model: str
    # Drehung, die die Vorverarbeitung angewandt hat, bevor die Engine das Bild
    # sah. Ohne diesen Wert lässt sich später nicht auf das Original zurück.
    rotation_deg: int = 0
    ms: int = 0

    @property
    def mean_conf(self) -> float:
        """Nach Textlänge gewichtetes Mittel der Konfidenzen.

        Gewichtet, weil Engines unterschiedlich stückeln: ein ungewichtetes
        Mittel bevorzugt sonst die Engine, die viele kurze Fragmente liefert.
        """
        total = sum(len(w.text) for w in self.words)
        if total == 0:
            return 0.0
        return sum(w.conf * len(w.text) for w in self.words) / total

    def to_raw(self) -> dict[str, Any]:
        """Serialisierung für ``attachments.ocr_raw`` (JSONB)."""
        return {
            "v": OCR_RAW_VERSION,
            "model": self.model,
            "width": self.width,
            "height": self.height,
            "rotation_deg": self.rotation_deg,
            "ms": self.ms,
            "words": [w.to_raw() for w in self.words],
        }

    @classmethod
    def from_raw(cls, d: dict[str, Any]) -> OCRPage:
        if d.get("v") != OCR_RAW_VERSION:
            raise ValueError(f"ocr_raw-Version {d.get('v')!r} wird nicht gelesen")
        return cls(
            words=tuple(OCRWord.from_raw(w) for w in d["words"]),
            width=int(d["width"]),
            height=int(d["height"]),
            model=d["model"],
            rotation_deg=int(d.get("rotation_deg", 0)),
            ms=int(d.get("ms", 0)),
        )


@dataclass(frozen=True, slots=True)
class OCRResult:
    """Was eine Engine zurückgibt. Landet 1:1 in den ocr_*-Spalten."""

    status: str
    raw: dict[str, Any] | None = None
    model: str | None = None

    def __post_init__(self) -> None:
        # Invariante aus CLAUDE.md, hier als Code statt nur als Prosa:
        # 'done' heißt in dieser App "von einem Menschen geprüft und gebucht"
        # und wird ausschließlich in app/services/booking.py gesetzt. Eine
        # Engine, die das selbst täte, macht Belege für die Retention löschbar,
        # bevor sie auf der Prüfseite waren — das Bild wäre weg, ungesehen.
        if self.status == OCR_DONE:
            raise ValueError(
                "Eine OCR-Engine darf ocr_status='done' nicht setzen — "
                "erlaubt sind needs_review, failed oder skipped."
            )


@runtime_checkable
class OCREngine(Protocol):
    """Vertrag für alle OCR-Implementierungen."""

    name: str

    async def extract(self, *, file_path: Path, mime_type: str | None) -> OCRResult:
        """Liest den Beleg aus.

        Darf nicht werfen, wenn die Erkennung nur fehlschlägt — dann
        ``OCRResult(status="failed", …)`` zurückgeben. Exceptions sind für
        echte Programmfehler reserviert.
        """
        ...


class NoopOCR:
    """Platzhalter-Engine: tut nichts und sagt das auch.

    Setzt ``ocr_status='skipped'``. Beachten: 'skipped' steht **nicht** in
    ``DELETABLE_OCR_STATUSES`` — solange diese Engine aktiv ist, räumt die
    Beleg-Retention also nichts von der Platte. Siehe app/services/retention.py.
    """

    name = "noop"

    async def extract(self, *, file_path: Path, mime_type: str | None) -> OCRResult:
        return OCRResult(status=OCR_SKIPPED, raw=None, model=self.name)


def get_ocr_engine() -> OCREngine:
    """Einziger Ort, an dem die aktive Engine ausgewählt wird.

    Ausschlaggebend ist ``OCR_URL``: ist sie gesetzt, spricht die App den
    OCR-Service an; ist sie leer, bleibt es beim Platzhalter. Damit läuft die
    Anwendung auch ohne OCR-Container weiter — Uploads landen dann auf
    ``skipped`` und die Prüfseite füllt man von Hand, so wie bisher.
    """
    # Import hier und nicht oben: app.config zieht pydantic-settings, und diese
    # Datei ist der Vertrag, den auch das Bake-off-Harness importiert.
    from app.config import get_settings

    settings = get_settings()
    if not settings.ocr_url:
        return NoopOCR()

    from app.ocr.http_engine import HTTPOCREngine

    return HTTPOCREngine(settings.ocr_url, timeout_s=settings.ocr_timeout_s)
