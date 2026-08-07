"""Engine, die einen externen OCR-Service über HTTP anspricht.

Die App macht hier bewusst **nichts** an Bildverarbeitung: sie schickt die Datei
so, wie sie auf der Platte liegt, und bekommt Wörter zurück. Skalieren,
Graustufen, Kontrast und die Drehungs-Rückfallebene stecken im Service
(``ocr/preprocess.py``, ``ocr/server.py``). Damit bleibt das App-Image frei von
opencv und Torch, und wo der Service läuft, ist eine Zeile in ``.env``.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

import httpx

from app.models.attachment import OCR_FAILED, OCR_NEEDS_REVIEW
from app.ocr.base import OCRPage, OCRResult, OCRWord

log = logging.getLogger(__name__)


class HTTPOCREngine:
    """Spricht den OCR-Service aus ``ocr/`` an.

    Der Vertrag ist derselbe, gegen den die vier Bake-off-Kandidaten gemessen
    wurden (siehe ``tools/ocr-bakeoff/README.md``). Ein Engine-Wechsel ist
    deshalb ein Austausch des Containers, nicht dieser Klasse.
    """

    name = "http"

    def __init__(self, base_url: str, *, timeout_s: float = 120.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s

    async def extract(self, *, file_path: Path, mime_type: str | None) -> OCRResult:
        started = time.perf_counter()
        try:
            payload = await self._post(file_path, mime_type)
            # Das Auswerten gehört mit in den try: eine Antwort mit 200 und
            # unerwartetem Aufbau — falscher Dienst hinter der URL, eine
            # Version weiter, ein Proxy, der eine Fehlerseite als JSON liefert —
            # ist genauso ein Ausfall wie eine verweigerte Verbindung, und darf
            # den Beleg genauso wenig verlieren.
            page = self._to_page(payload)
        except Exception:
            # Ein nicht erreichbarer oder fehlerhafter Service darf den Beleg
            # nicht verlieren: die Datei bleibt liegen, 'failed' ist wieder
            # aufgreifbar, und die Retention rührt nichts an, was nicht 'done'
            # ist. Deshalb hier fangen statt werfen — so steht es im Protokoll
            # in app/ocr/base.py.
            log.exception("OCR-Service %s nicht erreichbar oder fehlerhaft", self.base_url)
            return OCRResult(status=OCR_FAILED, raw=None, model=self.name)

        log.info(
            "OCR: %d Wörter, Drehung %d°, Konfidenz %.2f, %.1f s",
            len(page.words),
            page.rotation_deg,
            page.mean_conf,
            time.perf_counter() - started,
        )

        # Immer 'needs_review', nie 'done'. 'done' heißt in dieser App "von
        # einem Menschen geprüft und gebucht" und wird ausschließlich in
        # app/services/booking.py gesetzt — eine Engine, die es selbst setzte,
        # machte den Beleg für die Retention löschbar, bevor er auf der
        # Prüfseite war. OCRResult wirft, falls es hier doch jemand versucht.
        return OCRResult(status=OCR_NEEDS_REVIEW, raw=page.to_raw(), model=page.model)

    async def _post(self, file_path: Path, mime_type: str | None) -> dict[str, Any]:
        content = file_path.read_bytes()
        async with httpx.AsyncClient(base_url=self.base_url, timeout=self.timeout_s) as client:
            response = await client.post(
                "/ocr",
                files={"image": (file_path.name, content, mime_type or "application/octet-stream")},
            )
            response.raise_for_status()
            return response.json()

    def _to_page(self, payload: dict[str, Any]) -> OCRPage:
        return OCRPage(
            words=tuple(OCRWord.from_raw(w) for w in payload["words"]),
            width=int(payload["width"]),
            height=int(payload["height"]),
            model=payload.get("model") or self.name,
            rotation_deg=int(payload.get("rotation_deg", 0)),
            ms=int(payload.get("ms", 0)),
        )
