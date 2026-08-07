"""Der OCR-Vertrag: Datentypen und die Statusinvariante der Engines."""

from __future__ import annotations

import pytest

from app.models.attachment import OCR_DONE, OCR_FAILED, OCR_NEEDS_REVIEW, OCR_SKIPPED
from app.ocr.base import OCR_RAW_VERSION, NoopOCR, OCRPage, OCRResult, OCRWord


def _word(text: str, x0: float, y0: float, x1: float, y1: float, conf: float) -> OCRWord:
    return OCRWord(
        text=text,
        quad=((x0, y0), (x1, y0), (x1, y1), (x0, y1)),
        conf=conf,
    )


class TestStatusInvariante:
    """Eine Engine darf 'done' nicht setzen — sonst räumt die Retention Bilder
    weg, die noch nie jemand auf der Prüfseite gesehen hat."""

    def test_done_wird_abgelehnt(self) -> None:
        with pytest.raises(ValueError, match="done"):
            OCRResult(status=OCR_DONE)

    @pytest.mark.parametrize("status", [OCR_NEEDS_REVIEW, OCR_FAILED, OCR_SKIPPED])
    def test_erlaubte_status(self, status: str) -> None:
        assert OCRResult(status=status).status == status

    async def test_noop_engine_haelt_sich_daran(self, tmp_path) -> None:
        result = await NoopOCR().extract(file_path=tmp_path / "x.png", mime_type="image/png")
        assert result.status == OCR_SKIPPED


class TestGeometrie:
    def test_bbox_aus_gedrehtem_viereck(self) -> None:
        # Bewusst kein achsenparalleles Viereck: Detektoren liefern gedrehte
        # Kästen, und die Umfassung muss trotzdem stimmen.
        word = OCRWord(text="BANANE", quad=((10, 12), (60, 8), (62, 20), (12, 24)), conf=0.9)
        assert word.bbox == (10, 8, 62, 24)
        assert word.center_y == 16
        assert word.height == 16


class TestKonfidenz:
    def test_mittel_ist_nach_textlaenge_gewichtet(self) -> None:
        # Ungewichtet wären das 0.5. Gewichtet zählt das lange, sichere Wort
        # stärker als das kurze, unsichere — sonst bevorzugt der Vergleich
        # Engines, die viele kurze Fragmente liefern.
        page = OCRPage(
            words=(_word("A", 0, 0, 5, 10, 0.0), _word("BANANE", 0, 0, 60, 10, 1.0)),
            width=100,
            height=50,
            model="test",
        )
        assert page.mean_conf == pytest.approx(6 / 7)

    def test_leere_seite_hat_konfidenz_null(self) -> None:
        page = OCRPage(words=(), width=100, height=50, model="test")
        assert page.mean_conf == 0.0


class TestSerialisierung:
    def test_hin_und_zurueck(self) -> None:
        page = OCRPage(
            words=(_word("PFAND", 1.5, 2.5, 40.0, 18.0, 0.87),),
            width=1800,
            height=1200,
            model="test-engine",
            rotation_deg=90,
            ms=1234,
        )
        raw = page.to_raw()
        assert raw["v"] == OCR_RAW_VERSION

        wieder = OCRPage.from_raw(raw)
        assert wieder == page

    def test_fremde_version_wird_nicht_stillschweigend_gelesen(self) -> None:
        # Die Bilder fliegen irgendwann von der Platte, ocr_raw bleibt. Ein
        # Formatwechsel muss auffallen und darf nicht als Fehlinterpretation
        # alter Zeilen durchgehen.
        page = OCRPage(words=(), width=10, height=10, model="test")
        raw = page.to_raw() | {"v": OCR_RAW_VERSION + 1}
        with pytest.raises(ValueError, match="Version"):
            OCRPage.from_raw(raw)
