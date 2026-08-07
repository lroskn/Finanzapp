"""Die HTTP-Engine gegen einen nachgebildeten OCR-Service.

Kein echter docTR-Container: der wiegt 2,5 GB und lädt acht Sekunden Modelle.
Getestet wird das, was die App selbst tut — Antwort auf ``OCRPage`` abbilden,
den Status setzen und einen kaputten Dienst überleben. Ob docTR gut liest, ist
Sache des Bake-offs unter ``tools/ocr-bakeoff/``, nicht dieser Datei.
"""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from app.models.attachment import OCR_FAILED, OCR_NEEDS_REVIEW
from app.ocr.base import OCRPage, get_ocr_engine
from app.ocr.http_engine import HTTPOCREngine

ANTWORT = {
    "words": [
        {"text": "BANANE", "quad": [[10, 100], [90, 100], [90, 120], [10, 120]], "conf": 0.91},
        {"text": "2,69", "quad": [[300, 101], [360, 101], [360, 119], [300, 119]], "conf": 0.83},
    ],
    "width": 1200,
    "height": 1800,
    "rotation_deg": 90,
    "mean_conf": 0.8768,
    "ms": 2440,
    "model": "doctr-0.10.0-db_resnet50+crnn_vgg16_bn",
}


def _engine(handler) -> HTTPOCREngine:
    """Engine, deren Transport auf einen Handler statt aufs Netz zeigt."""
    engine = HTTPOCREngine("http://ocr:8080", timeout_s=5.0)
    transport = httpx.MockTransport(handler)

    async def _post(file_path: Path, mime_type: str | None) -> dict:
        content = file_path.read_bytes()
        async with httpx.AsyncClient(
            base_url=engine.base_url, timeout=engine.timeout_s, transport=transport
        ) as client:
            response = await client.post(
                "/ocr",
                files={"image": (file_path.name, content, mime_type or "image/png")},
            )
            response.raise_for_status()
            return response.json()

    engine._post = _post  # type: ignore[method-assign]
    return engine


@pytest.fixture
def beleg(tmp_path: Path) -> Path:
    path = tmp_path / "bon.png"
    path.write_bytes(b"nicht wirklich ein PNG, der Dienst ist nachgebildet")
    return path


class TestErfolgsfall:
    async def test_status_ist_needs_review(self, beleg: Path) -> None:
        engine = _engine(lambda request: httpx.Response(200, json=ANTWORT))
        result = await engine.extract(file_path=beleg, mime_type="image/png")

        # Und ausdrücklich nicht 'done': das setzt nur app/services/booking.py,
        # wenn ein Mensch auf der Prüfseite bestätigt hat. Sonst räumt die
        # Retention das Bild weg, bevor es jemand gesehen hat.
        assert result.status == OCR_NEEDS_REVIEW
        assert result.model == ANTWORT["model"]

    async def test_antwort_wird_zur_ocr_page(self, beleg: Path) -> None:
        engine = _engine(lambda request: httpx.Response(200, json=ANTWORT))
        result = await engine.extract(file_path=beleg, mime_type="image/png")

        page = OCRPage.from_raw(result.raw)
        assert [w.text for w in page.words] == ["BANANE", "2,69"]
        assert page.rotation_deg == 90
        assert page.width == 1200

        # Die beiden Wörter stehen auf derselben Höhe — genau die Eigenschaft,
        # aus der der spätere Zeilenparser Name und Preis zusammenbringt.
        assert abs(page.words[0].center_y - page.words[1].center_y) < 2

    async def test_raw_ueberlebt_die_runde_durch_jsonb(self, beleg: Path) -> None:
        # ocr_raw bleibt dauerhaft, das Bild nicht. Was hier abgelegt wird, muss
        # später wieder lesbar sein.
        engine = _engine(lambda request: httpx.Response(200, json=ANTWORT))
        result = await engine.extract(file_path=beleg, mime_type="image/png")
        assert OCRPage.from_raw(result.raw).to_raw() == result.raw


class TestFehlerfall:
    """Ein kaputter Dienst darf den Beleg nicht verlieren.

    'failed' ist wieder aufgreifbar und steht nicht in DELETABLE_OCR_STATUSES —
    die Datei bleibt liegen, die Prüfseite funktioniert weiter von Hand.
    """

    async def test_serverfehler(self, beleg: Path) -> None:
        engine = _engine(lambda request: httpx.Response(500, text="kaputt"))
        result = await engine.extract(file_path=beleg, mime_type="image/png")
        assert result.status == OCR_FAILED
        assert result.raw is None

    async def test_dienst_nicht_erreichbar(self, beleg: Path) -> None:
        def verweigert(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("Connection refused", request=request)

        engine = _engine(verweigert)
        result = await engine.extract(file_path=beleg, mime_type="image/png")
        assert result.status == OCR_FAILED

    async def test_unbrauchbare_antwort(self, beleg: Path) -> None:
        engine = _engine(lambda request: httpx.Response(200, json={"was": "anderes"}))
        result = await engine.extract(file_path=beleg, mime_type="image/png")
        assert result.status == OCR_FAILED


class TestEngineWahl:
    """``OCR_URL`` entscheidet, sonst nichts."""

    def test_ohne_url_bleibt_noop(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from app.config import get_settings

        monkeypatch.setenv("OCR_URL", "")
        get_settings.cache_clear()
        try:
            assert get_ocr_engine().name == "noop"
        finally:
            get_settings.cache_clear()

    def test_mit_url_wird_http_engine(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from app.config import get_settings

        monkeypatch.setenv("OCR_URL", "http://ocr:8080")
        get_settings.cache_clear()
        try:
            engine = get_ocr_engine()
            assert isinstance(engine, HTTPOCREngine)
            assert engine.base_url == "http://ocr:8080"
        finally:
            get_settings.cache_clear()

    def test_schraegstrich_am_ende_stoert_nicht(self) -> None:
        assert HTTPOCREngine("http://ocr:8080/").base_url == "http://ocr:8080"
