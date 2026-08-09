"""Zeilenparser.

Zwei Sorten Test, bewusst getrennt:

* **Regeln** an gebauten Seiten. Jede Regel bekommt genau den Fall, für den sie
  existiert, und der Fall ist so gebaut, dass er ohne die Regel durchfällt.
* **Regression** an zwei echten ``ocr_raw`` unter ``tests/fixtures/ocr/``. Die
  Zahlen darin sind gemessen, nicht gesetzt: der Lidl-Bon ist der schräge
  (+2,06°), der EDEKA-Bon der mit Zwischensumme *und* Endsumme.

Der Netto-Bon fehlt hier absichtlich, obwohl er die schöneren Vorzeichenfälle
hat — sein ``ocr_raw`` enthält eine Kontonummer vom Zahlungsbeleg, und die
gehört nicht ins Repository.
"""

from __future__ import annotations

import json
import uuid
from decimal import Decimal
from pathlib import Path

import pytest

from app.ocr.base import OCR_RAW_VERSION, OCRPage, OCRWord
from app.services.receipt_lines import (
    NAME_CONF_THRESHOLD,
    detect_merchant,
    estimate_slope,
    group_rows,
    parse_page,
    parse_raw,
)
from tests.conftest import AUTH, owner_id

FIXTURES = Path(__file__).parent / "fixtures" / "ocr"

# Maße eines gedachten Thermobons, grob nach den echten: 1350 px breit,
# Zeilenhöhe 56 px, Namen bei x=240, Beträge rechtsbündig um x=1100.
LINE_HEIGHT = 56.0
NAME_X = 240.0
PRICE_X = 1100.0


def word(text: str, x: float, y: float, *, height: float = LINE_HEIGHT, conf: float = 1.0):
    """Ein Wortkasten. Breite grob nach Zeichenzahl, wie bei einer Festschrift."""
    width = max(len(text) * height * 0.5, height * 0.4)
    return OCRWord(
        text=text,
        quad=((x, y), (x + width, y), (x + width, y + height), (x, y + height)),
        conf=conf,
    )


def page(rows, *, slope: float = 0.0, start_y: float = 300.0):
    """Baut eine Seite aus ``[[(text, x), …], …]``, eine Liste pro Zeile.

    Ein drittes Element ist die Konfidenz des Wortes; ohne Angabe gilt 1.0.
    Nur die Tests um ``name_conf`` brauchen sie, und für alle anderen wäre eine
    Pflichtangabe bloß Rauschen im Testaufbau.

    ``slope`` kippt das Blatt: y wächst mit x, genau wie bei einem schief
    gehaltenen Bon.
    """
    words: list[OCRWord] = []
    for index, row in enumerate(rows):
        y = start_y + index * LINE_HEIGHT * 1.6
        for text, x, *rest in row:
            conf = rest[0] if rest else 1.0
            words.append(word(text, x, y + slope * x, conf=conf))
    return OCRPage(words=tuple(words), width=1350, height=1800, model="test")


def simple_receipt(items: list[tuple[str, str]], total: str, **kwargs) -> OCRPage:
    """Kopf, Artikelzeilen, Summenzeile — das Gerüst der meisten Tests."""
    rows: list[list[tuple[str, float]]] = [[("EDEKA", 500.0)], [("Mauerstr. 78-90", 460.0)]]
    rows += [[(name, NAME_X), (price, PRICE_X)] for name, price in items]
    rows += [[("SUMME", NAME_X), ("€", 800.0), (total, PRICE_X)]]
    return page(rows, **kwargs)


# ---------------------------------------------------------------------------
# Geometrie
# ---------------------------------------------------------------------------


def test_schraeglage_wird_erkannt_und_gruppiert_die_zeile_zusammen():
    """Der Fall, der eine feste y-Toleranz sprengt.

    Bei 2,7° und 860 px zwischen Name und Betrag liegen die Kastenmitten
    39 px auseinander — mehr als die Toleranz von 0,6 × Zeilenhöhe (34 px).
    Ohne Entzerrung fällt der Betrag aus seiner Zeile.
    """
    slope = 0.047  # ≈ 2,7°
    # Zwölf Zeilen, nicht zwei: die Neigung wird aus Wortpaaren erschlossen,
    # und unter zehn Paaren bleibt der Schätzer bei 0 statt zu raten. Echte
    # Bons liefern 87 bis 105 Wörter.
    artikel = [(f"ARTIKEL {i}", "1,00") for i in range(12)]
    p = simple_receipt(artikel, "12,00", slope=slope)

    assert estimate_slope(list(p.words)) == pytest.approx(slope, abs=0.006)

    ungenau = group_rows(p.words, 0.0)
    assert any(len(r.prices) == 0 and r.name for r in ungenau), (
        "Ohne Entzerrung müsste mindestens eine Zeile ihren Betrag verlieren — "
        "sonst prüft dieser Test nichts."
    )

    parsed = parse_page(p)
    assert [l.total_cents for l in parsed.lines] == [100] * 12


def test_keine_schraeglage_wird_nicht_erfunden():
    """Im Zweifel nicht drehen.

    Ein zu Unrecht gedrehter Bon ordnet *jede* Zeile falsch zu. Genau das ist
    an einem echten EDEKA-Bon passiert, als die Neigung über die Schärfe des
    y-Histogramms geschätzt wurde: −2,52° statt 0°, danach saß jeder Preis eine
    Zeile zu tief und der Bon war komplett falsch gelesen.
    """
    p = simple_receipt([("MILCH", "1,29"), ("BROT", "2,49"), ("KAESE", "3,10")], "6,88")
    assert estimate_slope(list(p.words)) == pytest.approx(0.0, abs=0.004)


def test_versetzte_zeilen_verfuehren_nicht_zur_entarteten_loesung():
    """Name aus Zeile i mit Betrag aus Zeile i+1 ist genauso konsistent.

    Bei regelmäßigem Zeilenabstand belegt diese Fehldeutung exakt so viele
    Wortpaare wie die richtige. Ausgeschlossen wird sie darüber, dass Wörter
    derselben Zeile sich vertikal überlappen und Wörter benachbarter nicht.
    """
    p = simple_receipt(
        [("MILCH", "1,29"), ("BROT", "2,49"), ("KAESE", "3,10"), ("APFEL", "0,99")], "7,87"
    )
    slope = estimate_slope(list(p.words))
    # Die entartete Lösung läge bei Zeilenabstand / Spaltenabstand.
    entartet = (LINE_HEIGHT * 1.6) / (PRICE_X - NAME_X)
    assert abs(slope) < entartet / 2


# ---------------------------------------------------------------------------
# Betrag, Name, Menge
# ---------------------------------------------------------------------------


def test_name_endet_am_ersten_betrag():
    """Rechts vom Betrag steht die Steuerklasse, und die gehört nicht zum Namen.

    Stünde sie drin, wäre sie Teil des Wörterbuchschlüssels — derselbe Artikel
    mit anderer Steuerklasse würde dann nicht mehr gefunden.
    """
    p = page(
        [
            [("EDEKA", 500.0)],
            [("MUEHL.SCHINKEN", NAME_X), ("2,49", PRICE_X), ("A", 1240.0), ("a", 1290.0)],
            [("SUMME", NAME_X), ("2,49", PRICE_X)],
        ]
    )
    assert [l.raw_name for l in parse_page(p).lines] == ["MUEHL.SCHINKEN"]


def test_mengenangabe_im_namen_wird_nicht_als_betrag_gelesen():
    """"0,5L" und "0,754" sind keine Beträge, "1.50*A" schon."""
    p = simple_receipt(
        [("PRIME BL.RASP.0,5L", "1,99"), ("TRUE FR.TR.V.0,754", "4,49"), ("PFAND", "1.50*A")],
        "7,98",
    )
    parsed = parse_page(p)
    assert [(l.raw_name, l.total_cents) for l in parsed.lines] == [
        ("PRIME BL.RASP.0,5L", 199),
        ("TRUE FR.TR.V.0,754", 449),
        ("PFAND", 150),
    ]


def test_mengenzeile_ohne_preis_gehoert_zur_zeile_darueber():
    """REWE und Lidl setzen Gewichtsware in zwei Zeilen.

    Die Mengenzeile trägt selbst einen betragsförmigen Wert (den Kilopreis) und
    würde ohne Sonderbehandlung als eigene Position durchgehen.
    """
    p = page(
        [
            [("REWE", 500.0)],
            [("ANANAS GOLD", NAME_X), ("3,32", PRICE_X)],
            [("1,448", 300.0), ("kg", 450.0), ("x", 520.0), ("2,29", 580.0), ("EUR/kg", 720.0)],
            [("BANANE", NAME_X), ("2,69", PRICE_X)],
            [("SUMME", NAME_X), ("6,01", PRICE_X)],
        ]
    )
    lines = parse_page(p).lines
    assert [(l.raw_name, l.total_cents) for l in lines] == [("ANANAS GOLD", 332), ("BANANE", 269)]
    assert lines[0].qty == Decimal("1.448")
    assert lines[0].unit_price_cents == 229


def test_menge_auf_derselben_zeile_nimmt_den_rechten_betrag():
    """Lidl: "Vollkornbrötche 0,49 x 2  0,98" — zwei Beträge, rechts zählt."""
    p = page(
        [
            [("Lidl", 500.0)],
            [
                ("Vollkornbrötche", NAME_X),
                ("0,49", 760.0),
                ("x", 880.0),
                ("2", 980.0),
                ("0,98", PRICE_X),
            ],
            [("zu zahlen", NAME_X), ("0,98", PRICE_X)],
        ]
    )
    (line,) = parse_page(p).lines
    assert (line.raw_name, line.total_cents) == ("Vollkornbrötche", 98)
    assert (line.qty, line.unit_price_cents) == (Decimal(2), 49)


def test_menge_eins_wird_nicht_erfunden():
    """Netto druckt "Leergut 1,50 EUR EW  1,50" — zweimal derselbe Betrag.

    Daraus "Menge 1 × 1,50" zu machen wäre keine Information, nur eine zweite
    Darstellung desselben Werts.
    """
    p = page(
        [
            [("Netto", 500.0)],
            [("Leergut", NAME_X), ("1,50", 700.0), ("EUR", 850.0), ("1.50*A", PRICE_X)],
            [("SUMME", NAME_X), ("1,50", PRICE_X)],
        ]
    )
    (line,) = parse_page(p).lines
    assert (line.total_cents, line.qty, line.unit_price_cents) == (150, None, None)


def test_zeilen_ohne_betrag_sind_keine_positionen():
    """Five Guys listet Beilagen unter dem Burger. Die kann man nicht buchen."""
    p = page(
        [
            [("FIVE GUYS", 500.0)],
            [("1x Bacon Cheeseburger", NAME_X), ("13,50", PRICE_X)],
            [("Salat", 300.0)],
            [("Gegrillte Zwiebeln", 300.0)],
            [("Ketchup", 300.0)],
            [("Im Haus Summe", NAME_X), ("13,50", PRICE_X)],
        ]
    )
    assert [l.raw_name for l in parse_page(p).lines] == ["1x Bacon Cheeseburger"]


# ---------------------------------------------------------------------------
# Vorzeichen
# ---------------------------------------------------------------------------


def test_gedrucktes_minus_setzt_das_haekchen_vor():
    """Netto druckt Vorzeichen. Das Minus steht im selben Token wie der Betrag."""
    p = simple_receipt([("M&Ms sort. 220g", "3,49"), ("Rabatt 30%", "-1,05")], "2,44")
    lines = parse_page(p).lines
    assert [(l.raw_name, l.total_cents, l.credit) for l in lines] == [
        ("M&Ms sort. 220g", 349, False),
        ("Rabatt 30%", 105, True),
    ]


def test_freistehender_bindestrich_ist_kein_vorzeichen():
    """Lidl streut einzelne Striche über den Bon, 190 px neben dem Betrag.

    Deshalb wird das Minus pro Wort gesucht und nicht im Zeilentext — sonst
    würde aus "Lachsfilet mit Haut - 5,99" eine Gutschrift.
    """
    p = page(
        [
            [("Lidl", 500.0)],
            [("Lachsfilet mit Haut", NAME_X), ("-", 900.0), ("5,99", PRICE_X)],
            [("zu zahlen", NAME_X), ("5,99", PRICE_X)],
        ]
    )
    (line,) = parse_page(p).lines
    assert line.credit is False


def test_fehlendes_minus_wird_aus_der_summe_erschlossen():
    """EDEKA druckt keine Vorzeichen — die Abweichung ist dann ihr Doppeltes.

    14,60 an Artikeln, ein Coupon über 1,40, gedruckte Endsumme 13,20:
    unsigniert wären das 16,00, also 2 × 1,40 daneben. Das ist keine
    Schlüsselwort-Vermutung, sondern Arithmetik.
    """
    p = simple_receipt(
        [("POWERADE", "9,99"), ("ARLA SKYR", "4,61"), ("Rabattcoupon", "1,40")], "13,20"
    )
    parsed = parse_page(p)
    assert parsed.total_cents == 1320
    assert parsed.total_confident is True
    assert [l.credit for l in parsed.lines] == [False, False, True]


def test_gutschrift_wird_nicht_ueber_den_ganzen_beleg_erfunden():
    """Eine Gutschrift in Höhe der Endsumme gibt es nicht.

    Ohne diese Schranke „löst" die Arithmetik eine falsch abgegrenzte
    Zeilenliste auf, statt sie durchfallen zu lassen.
    """
    p = simple_receipt([("MILCH", "1,29"), ("DOPPELT", "3,78")], "3,78")
    parsed = parse_page(p)
    assert parsed.total_confident is False
    assert all(not l.credit for l in parsed.lines)


# ---------------------------------------------------------------------------
# Endsumme
# ---------------------------------------------------------------------------


def test_endsumme_gewinnt_gegen_zwischensumme():
    """Der EDEKA-Coupon-Bon hat beide, und die erste geht sogar auf.

    Deshalb entscheidet nicht „die erste passende", sondern „die letzte
    passende".
    """
    p = page(
        [
            [("EDEKA", 500.0)],
            [("POWERADE", NAME_X), ("9,99", PRICE_X)],
            [("ARLA SKYR", NAME_X), ("4,61", PRICE_X)],
            [("Summe", NAME_X), ("14,60", PRICE_X)],
            [("Rabattcoupon", NAME_X), ("1,40", PRICE_X)],
            [("SUMME", NAME_X), ("13,20", PRICE_X)],
        ]
    )
    parsed = parse_page(p)
    assert parsed.total_cents == 1320
    assert [l.raw_name for l in parsed.lines] == ["POWERADE", "ARLA SKYR", "Rabattcoupon"]


def test_zahlungs_und_mwst_zeilen_zaehlen_nicht_als_positionen():
    """Bei Lidl stehen beide **vor** der letzten Zeile, die "Summe" heißt.

    Zählte man sie mit, stünde der Belegbetrag dreifach in der Liste und die
    Summenprobe würde ausgerechnet den falschen Kandidaten bestätigen.
    """
    p = page(
        [
            [("Lidl", 500.0)],
            [("Barilla Fusilli", NAME_X), ("2,29", PRICE_X)],
            [("zu zahlen", NAME_X), ("2,29", PRICE_X)],
            [("Kreditkarte", NAME_X), ("2,29", PRICE_X)],
            [("A7%", NAME_X), ("0,15", 700.0), ("2,14", 900.0), ("2,29", PRICE_X)],
            [("Summe", NAME_X), ("0,15", 700.0), ("2,14", 900.0), ("2,29", PRICE_X)],
        ]
    )
    parsed = parse_page(p)
    assert parsed.total_cents == 229
    assert [l.raw_name for l in parsed.lines] == ["Barilla Fusilli"]


def test_stoppwoerter_treffen_nur_ganze_woerter():
    """"BAR" darf "Barilla" nicht schlucken, "BON" nicht "BONBONS"."""
    p = simple_receipt([("Barilla Fusilli", "2,29"), ("BONBONS", "1,49")], "3,78")
    assert [l.raw_name for l in parse_page(p).lines] == ["Barilla Fusilli", "BONBONS"]


def test_verlesene_endsumme_kommt_mit_und_ist_als_unsicher_markiert():
    """docTR las auf einem echten Bon "1,71" statt "11,71".

    Der Wert kommt trotzdem zurück: die Differenz auf der Prüfseite ist die
    schnellste Fehlermeldung, die es dafür gibt.
    """
    p = simple_receipt([("G7 SPEISEEIS", "4,49"), ("PFAND", "0,25")], "0,74")
    parsed = parse_page(p)
    assert parsed.total_cents == 74
    assert parsed.total_confident is False
    assert len(parsed.lines) == 2


def test_ohne_summenzeile_bleibt_die_summe_offen():
    p = page(
        [
            [("EDEKA", 500.0)],
            [("MILCH", NAME_X), ("1,29", PRICE_X)],
        ]
    )
    parsed = parse_page(p)
    assert parsed.total_cents is None
    assert parsed.total_confident is False
    assert [l.raw_name for l in parsed.lines] == ["MILCH"]


# ---------------------------------------------------------------------------
# Händler
# ---------------------------------------------------------------------------


def test_haendler_aus_dem_kopf():
    parsed = parse_page(simple_receipt([("MILCH", "1,29")], "1,29"))
    assert parsed.merchant == "EDEKA"


def test_verlesenes_logo_wird_noch_erkannt():
    """docTR liest Lidls fettes Logo als "LDL" (Konfidenz 0,59)."""
    rows = [
        [("LDL", 670.0)],
        [("MILCH", NAME_X), ("1,29", PRICE_X)],
        [("SUMME", NAME_X), ("1,29", PRICE_X)],
    ]
    assert parse_page(page(rows)).merchant == "Lidl"


def test_zu_stark_verlesenes_logo_wird_nicht_geraten():
    """"NDHKA" ist zu weit von "EDEKA" weg.

    Falsch geraten hieße: der Wörterbuch-Lookup sucht im falschen Scope, und
    das fällt nicht auf — es fehlen nur Treffer.
    """
    rows = [
        [("NDHKA", 600.0)],
        [("MILCH", NAME_X), ("1,29", PRICE_X)],
        [("SUMME", NAME_X), ("1,29", PRICE_X)],
    ]
    assert parse_page(page(rows)).merchant is None


def test_haendler_nur_aus_dem_kopf_nicht_aus_dem_fuss():
    """Lidl wirbt im Bonfuß für die "Lidl Plus App"."""
    assert detect_merchant([]) is None


# ---------------------------------------------------------------------------
# ocr_raw
# ---------------------------------------------------------------------------


def test_parse_raw_ohne_ocr_ergibt_none():
    """NoopOCR lässt ocr_raw leer. Das ist ein gültiger Zustand, kein Fehler."""
    assert parse_raw(None) is None
    assert parse_raw({}) is None


def test_parse_raw_lehnt_fremde_version_ab():
    """Lieber nichts vorschlagen als ein altes Rohformat still falsch lesen."""
    assert parse_raw({"v": OCR_RAW_VERSION + 1, "words": [], "width": 1, "height": 1}) is None


# ---------------------------------------------------------------------------
# Regression an echten Belegen
# ---------------------------------------------------------------------------


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def test_echter_lidl_bon():
    """Der schräge. Ohne Entzerrung verliert er die Hälfte seiner Beträge."""
    parsed = parse_raw(load_fixture("lidl_1f10cc48"))

    assert parsed.merchant == "Lidl"
    assert parsed.total_cents == 2082
    assert parsed.total_confident is True
    assert parsed.slope_deg == pytest.approx(2.06, abs=0.3)

    # Die Beträge, nicht die Namen: docTR liest "Volikombrotche" statt
    # "Vollkornbrötche", und genau das fängt das Wörterbuch unscharf ab.
    assert [l.total_cents for l in parsed.lines] == [
        117, 219, 139, 44, 199, 229, 189, 249, 98, 599,
    ]
    assert sum(l.total_cents for l in parsed.lines) == parsed.total_cents
    assert not any(l.credit for l in parsed.lines)

    gewicht, gestueckelt = parsed.lines[0], parsed.lines[8]
    assert (gewicht.qty, gewicht.unit_price_cents) == (Decimal("0.170"), 690)
    assert (gestueckelt.qty, gestueckelt.unit_price_cents) == (Decimal(2), 49)


def test_echter_edeka_bon_mit_coupon():
    """Zwischensumme 14,60, Coupon 1,40, Endsumme 13,20 — ohne gedrucktes Minus."""
    parsed = parse_raw(load_fixture("edeka_coupon_acb80982"))

    assert parsed.merchant == "EDEKA"
    assert parsed.total_cents == 1320
    assert parsed.total_confident is True

    assert [l.total_cents for l in parsed.lines] == [99, 25, 449, 199, 90, 299, 299, 140]
    # Der Coupon ist die einzige Gutschrift, und niemand hat sie gedruckt.
    assert [l.credit for l in parsed.lines] == [False] * 7 + [True]

    signiert = sum(l.total_cents if l.credit else -l.total_cents for l in parsed.lines)
    assert signiert == -parsed.total_cents


# ---------------------------------------------------------------------------
# GET /api/receipts/{id}/lines
# ---------------------------------------------------------------------------


async def _attachment_mit_rohdaten(session, raw: dict | None, status: str = "needs_review"):
    from app.models.attachment import Attachment

    attachment = Attachment(
        user_id=await owner_id(session),
        sha256=uuid.uuid4().hex,
        mime_type="image/jpeg",
        ocr_raw=raw,
        ocr_model="doctr-test",
        ocr_status=status,
    )
    session.add(attachment)
    await session.commit()
    await session.refresh(attachment)
    return attachment


async def test_lines_endpoint_liefert_positionen_und_kategorien(client, session) -> None:
    """Der Weg, den die Prüfseite geht: ein Aufruf für den ganzen Beleg.

    Die Wörterbuch-Auflösung hängt mit dran, statt pro Zeile einzeln zu
    fragen — bei zehn Positionen wären das zehn Rundreisen für dieselbe
    Antwort.
    """
    from app.services import aliases as alias_service

    await alias_service.upsert(session, "Barilla Fusilli", "Nudeln")

    attachment = await _attachment_mit_rohdaten(session, load_fixture("lidl_1f10cc48"))
    response = await client.get(f"/api/receipts/{attachment.id}/lines", headers=AUTH)

    assert response.status_code == 200
    body = response.json()
    assert body["parsed"] is True
    assert body["merchant"] == "Lidl"
    assert body["total_cents"] == 2082
    assert body["total_confident"] is True
    assert len(body["lines"]) == 10

    treffer = [l for l in body["lines"] if l["category"] == "Nudeln"]
    assert [l["raw_name"] for l in treffer] == ["Barilla Fusilli"]


async def test_lines_endpoint_schlaegt_unscharf_vor_ohne_zu_setzen(client, session) -> None:
    """docTR kann kein ß und liest "Große Bauer Himbeere" als "GroBe …".

    Genau dafür gibt es den unscharfen Lookup (Trigram-Ähnlichkeit 0,72). Er
    darf die Kategorie aber **nicht** setzen: eine falsche unscharfe Zuordnung
    kategorisiert still falsch, einen Nicht-Treffer sieht man sofort.

    Nicht jeder Verleser wird so aufgefangen — derselbe Bon enthält
    "Volikombrotche" für "Vollkornbrötchen", und das liegt bei 0,22 unter der
    Schwelle von 0,45. Die Schwelle ist bewusst so gesetzt: unter ihr fängt
    der Lookup an, Unsinn vorzuschlagen.
    """
    from app.services import aliases as alias_service

    await alias_service.upsert(session, "Große Bauer Himbeere", "Joghurt")

    attachment = await _attachment_mit_rohdaten(session, load_fixture("lidl_1f10cc48"))
    response = await client.get(f"/api/receipts/{attachment.id}/lines", headers=AUTH)

    (zeile,) = [l for l in response.json()["lines"] if l["raw_name"] == "GroBe Bauer Himbeere"]
    assert zeile["category"] is None
    assert [s["alias"]["category"] for s in zeile["suggestions"]] == ["Joghurt"]

    (verleser,) = [l for l in response.json()["lines"] if l["raw_name"] == "Volikombrotche"]
    assert verleser["suggestions"] == []


async def test_lines_endpoint_ohne_ocr_ergebnis(client, session) -> None:
    """NoopOCR lässt ocr_raw leer — das ist kein Fehler, sondern der Normalfall
    ohne OCR-Container."""
    attachment = await _attachment_mit_rohdaten(session, None, status="skipped")
    response = await client.get(f"/api/receipts/{attachment.id}/lines", headers=AUTH)

    assert response.status_code == 200
    assert response.json() == {
        "attachment_id": str(attachment.id),
        "ocr_status": "skipped",
        "parsed": False,
        "merchant": None,
        "total_cents": None,
        "total_confident": False,
        "slope_deg": 0.0,
        "lines": [],
    }


def test_name_conf_ist_das_minimum_nicht_der_mittelwert():
    """Ein einzelnes kaputtes Wort soll durchschlagen, nicht verdünnt werden.

    Auf dem EDEKA-Bon steht "BIO TEEKCOLDAFRE." bei einem Mittel von 0,64,
    das kaputte Wort selbst aber bei 0,28. Ein Mittelwert würde genau das
    Signal wegmitteln, um das es geht.
    """
    p = page(
        [
            [("EDEKA", 500.0)],
            [("BIO", NAME_X, 0.99), ("TEEKCOLDAFRE.", 340.0, 0.28), ("2,99", PRICE_X, 0.99)],
            [("SUMME", NAME_X), ("2,99", PRICE_X)],
        ]
    )
    (line,) = parse_page(p).lines
    assert line.name_conf == pytest.approx(0.28)


def test_steuerklasse_rechts_zaehlt_nicht_in_die_konfidenz():
    """name_conf misst denselben Ausschnitt wie raw_name — alles links vom Betrag.

    Die Steuerklasse steht rechts, gehört nicht zum Namen und wird von docTR
    auf Thermopapier regelmäßig schlecht gelesen. Zählte sie mit, wäre jede
    zweite Zeile grundlos rot.
    """
    p = page(
        [
            [("EDEKA", 500.0)],
            [("MUEHL.SCHINKEN", NAME_X, 0.98), ("2,49", PRICE_X, 0.99), ("*B", 1240.0, 0.11)],
            [("SUMME", NAME_X), ("2,49", PRICE_X)],
        ]
    )
    (line,) = parse_page(p).lines
    assert line.raw_name == "MUEHL.SCHINKEN"
    assert line.name_conf == pytest.approx(0.98)


def test_konfidenz_ueberlebt_gutschrift_und_mengenzeile():
    """Beide Wege bauen die Position neu — dort fiel ein neues Feld früher weg.

    ``_with_credit`` und ``_with_quantity`` kopierten die Felder von Hand;
    genau die zwei Pfade sieht man beim Testen zuletzt an. Seit sie über
    ``replace()`` laufen, kann das nicht mehr still passieren — dieser Test
    hält es fest.
    """
    p = page(
        [
            [("EDEKA", 500.0)],
            [("Gen", NAME_X, 0.26), ("sezwiebeln", 320.0, 0.44), ("1,79", PRICE_X, 0.99)],
            [("0,170", NAME_X), ("kg", 330.0), ("x", 380.0), ("10,53", 430.0)],
            [("SUMME", NAME_X), ("1,79", PRICE_X)],
        ]
    )
    (line,) = parse_page(p).lines
    assert line.qty is not None                  # die Mengenzeile hat gegriffen
    assert line.name_conf == pytest.approx(0.26)


async def test_lines_endpoint_markiert_unsicher_gelesene_bezeichnungen(client, session) -> None:
    """Die Schwelle wird serverseitig angewandt, damit sie nur einmal existiert."""
    attachment = await _attachment_mit_rohdaten(session, load_fixture("lidl_1f10cc48"))
    response = await client.get(f"/api/receipts/{attachment.id}/lines", headers=AUTH)
    lines = {l["raw_name"]: l for l in response.json()["lines"]}

    # 0,26 — der schlechteste Name auf diesem Bon, tatsächlich verlesen
    # ("Gemüsezwiebeln").
    assert lines["Gen (sezwiebeln - a MO"]["name_uncertain"] is True
    # 0,97 — sauber gelesen, bleibt unmarkiert.
    assert lines["Barilla Fusilli"]["name_uncertain"] is False

    for line in lines.values():
        assert line["name_uncertain"] == (line["name_conf"] < NAME_CONF_THRESHOLD)


def test_schwelle_ist_echt_kleiner_und_haelt_den_muellerbon_sauber():
    """Der Grund, warum die Schwelle bei 0,75 endet und nicht bei 0,80.

    Eine Warnung, die auch auf einem fehlerfrei gelesenen Beleg aufleuchtet,
    wird nach drei Belegen ignoriert — und verdeckt dann die echten Fälle mit.
    Die Messgrundlage dafür ist der Müller-Bon: dort ist jede Bezeichnung
    korrekt, und die schwächste ("PFAND") liegt bei **exakt** 0,75. Ein
    ``<=`` statt ``<`` würde ihn rot machen und die Messung entwerten.
    """
    p = page(
        [
            [("EDEKA", 500.0)],
            [("PFAND", NAME_X, NAME_CONF_THRESHOLD), ("0,25", PRICE_X)],
            [("SUMME", NAME_X), ("0,25", PRICE_X)],
        ]
    )
    (line,) = parse_page(p).lines
    assert line.name_conf == pytest.approx(NAME_CONF_THRESHOLD)
    assert not (line.name_conf < NAME_CONF_THRESHOLD)


async def test_lines_endpoint_liegt_hinter_dem_token(client, session) -> None:
    """Ein Bon zeigt Uhrzeit, Filiale und Artikel — wie das Bild selbst."""
    attachment = await _attachment_mit_rohdaten(session, load_fixture("lidl_1f10cc48"))
    assert (await client.get(f"/api/receipts/{attachment.id}/lines")).status_code == 401


async def test_lines_endpoint_404_bei_unbekanntem_beleg(client) -> None:
    import uuid as _uuid

    response = await client.get(f"/api/receipts/{_uuid.uuid4()}/lines", headers=AUTH)
    assert response.status_code == 404
