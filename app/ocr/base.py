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

from app.models.attachment import OCR_SKIPPED


@dataclass(frozen=True, slots=True)
class OCRResult:
    """Was eine Engine zurückgibt. Landet 1:1 in den ocr_*-Spalten."""

    status: str
    raw: dict[str, Any] | None = None
    model: str | None = None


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

    Wenn echtes OCR dazukommt, wird hier anhand einer Env-Variable
    umgeschaltet — die Aufrufer in app/ocr/tasks.py bleiben unverändert.
    """
    return NoopOCR()
