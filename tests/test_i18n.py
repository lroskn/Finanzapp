"""Mehrsprachigkeit: Kataloge, Formate und die Seiten in allen drei Sprachen.

Der teuerste Fehler hier ist keiner, der auffällt. Eine fehlende Übersetzung
sieht auf einer deutschen Oberfläche völlig richtig aus — sie fällt erst
jemandem auf, der die App auf Spanisch benutzt, und der sagt es niemandem.
Deshalb prüft dieses Modul in erster Linie **Vollständigkeit**:

* dieselben Schlüssel in allen drei Katalogen,
* dieselben Platzhalter in jedem Schlüssel,
* jeder Schlüssel, den ein Template benutzt, existiert auch,
* und keine Seite bleibt beim Rendern in einer fremden Sprache hängen.

Was hier bewusst **nicht** geprüft wird, ist die Qualität der Übersetzung. Das
kann kein Test.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app import i18n
from app.money import format_cents, format_percent, format_qty
from app.schemas.auth import LanguageChange
from app.services import reporting
from tests.conftest import AUTH, TEST_HANDLE

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "app" / "templates"
PLACEHOLDER = re.compile(r"\{(\w+)\}")

# t('foo.bar') und t("foo.bar") im Template — der erste Parameter ist der
# Schlüssel, alles danach sind benannte Argumente und interessieren hier nicht.
TEMPLATE_KEY = re.compile(r"\bt\(\s*['\"]([a-z_][\w.]*)['\"]")


# --------------------------------------------------------------------------- #
# Kataloge
# --------------------------------------------------------------------------- #


def test_alle_sprachen_kennen_dieselben_schluessel() -> None:
    """Der eigentliche Zweck dieses Moduls.

    Ohne diese Prüfung fällt eine vergessene Übersetzung nirgends auf: ``t()``
    weicht auf Deutsch aus, und die Seite sieht heil aus.
    """
    reference = set(i18n.CATALOGS[i18n.DEFAULT_LANGUAGE])
    for lang in i18n.LANGUAGES:
        assert set(i18n.CATALOGS[lang]) == reference, f"Katalog {lang} weicht ab"


@pytest.mark.parametrize("lang", [code for code in i18n.LANGUAGES if code != "de"])
def test_platzhalter_sind_in_jeder_sprache_dieselben(lang: str) -> None:
    """Ein verlorener ``{amount}`` wird zu einer Meldung ohne Betrag.

    Das ist der Fehler, der beim Übersetzen am leichtesten passiert und beim
    Lesen am schwersten auffällt — der Satz liest sich ja weiterhin flüssig.
    """
    for key, german in i18n.CATALOGS["de"].items():
        assert PLACEHOLDER.findall(german).sort() == PLACEHOLDER.findall(
            i18n.CATALOGS[lang][key]
        ).sort(), f"{lang}:{key}"


def test_gebeugte_schluessel_kommen_immer_als_paar() -> None:
    """``.one`` ohne ``.other`` liefert bei zwei Stück den Schlüsselnamen."""
    for lang, catalog in i18n.CATALOGS.items():
        for key in catalog:
            if key.endswith(".one"):
                assert f"{key[:-4]}.other" in catalog, f"{lang}: {key} ohne .other"
            if key.endswith(".other"):
                assert f"{key[:-6]}.one" in catalog, f"{lang}: {key} ohne .one"


def test_kein_template_benutzt_einen_unbekannten_schluessel() -> None:
    """Ein Tippfehler in ``t('nav.reprot')`` rendert stumm den Schlüssel selbst.

    ``t()`` wirft bewusst nicht — eine Seite soll wegen eines fehlenden Satzes
    nicht ausfallen. Der Preis dafür ist, dass ein Vertipper unbemerkt bleibt;
    diese Prüfung ist die Gegenleistung.
    """
    known = set(i18n.CATALOGS[i18n.DEFAULT_LANGUAGE])
    # Die gebeugten Schlüssel stehen im Katalog nur mit Endung, im Template
    # ohne — t() setzt sie über `count` selbst zusammen.
    known |= {k.rsplit(".", 1)[0] for k in known if k.endswith((".one", ".other"))}

    for template in sorted(TEMPLATE_DIR.glob("*.html")):
        for key in TEMPLATE_KEY.findall(template.read_text(encoding="utf-8")):
            assert key in known, f"{template.name}: unbekannter Schlüssel {key!r}"


def test_schema_und_katalog_kennen_dieselben_sprachen() -> None:
    """``LanguageChange`` ist ein ``Literal`` und damit eine zweite Liste.

    Zwei Listen, die dasselbe meinen, laufen auseinander — hier fiele es sonst
    erst auf, wenn jemand die neue Sprache im Umschalter wählt und eine 422
    bekommt.
    """
    literal = LanguageChange.model_fields["language"].annotation
    assert set(literal.__args__) == set(i18n.LANGUAGES)


# --------------------------------------------------------------------------- #
# Aushandlung und Formate
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("es-ES,es;q=0.9,en;q=0.8", "es"),
        ("en-GB", "en"),
        ("de-AT,de;q=0.9", "de"),
        # Nichts Unterstütztes: Deutsch, nicht die erstbeste fremde Sprache.
        ("fr-FR,fr;q=0.9", "de"),
        # Eine unbekannte Sprache darf ein späteres, echtes "de" nicht schlagen.
        ("fr;q=0.9,de;q=0.5", "de"),
        # q entscheidet, nicht die Reihenfolge.
        ("en;q=0.3,es;q=0.9", "es"),
        (None, "de"),
        ("", "de"),
        ("*", "de"),
    ],
)
def test_accept_language_aushandlung(header: str | None, expected: str) -> None:
    assert i18n.negotiate(header) == expected


@pytest.mark.parametrize(
    ("lang", "amount", "qty", "percent", "stamp"),
    [
        ("de", "-1.234,56 EUR", "1,448", "12,3 %", "09.08.2026 14:30"),
        ("en", "-1,234.56 EUR", "1.448", "12.3%", "Aug 9, 2026 14:30"),
        ("es", "-1.234,56 EUR", "1,448", "12,3 %", "9 ago 2026 14:30"),
    ],
)
def test_zahlen_und_datum_je_sprache(
    lang: str, amount: str, qty: str, percent: str, stamp: str
) -> None:
    """Englisch dreht Punkt und Komma um; Spanisch schreibt wie Deutsch.

    Der Datumsteil ist der eigentliche Grund für diese Tabelle: „08/09/2026"
    wäre in beiden Lesarten gültig und in einer davon falsch, deshalb steht im
    Englischen und Spanischen der Monatsname da.
    """
    when = datetime(2026, 8, 9, 14, 30, tzinfo=timezone.utc)
    assert format_cents(-123456, "EUR", lang) == amount
    assert format_qty(Decimal("1.448"), "—", lang) == qty
    assert format_percent(Decimal("12.3"), lang) == percent
    assert i18n.format_datetime(when, lang) == stamp


def test_unbekannte_sprache_faellt_still_auf_deutsch(session: AsyncSession) -> None:
    """Beim **Lesen** wird nicht geworfen.

    Ein kaputter Wert in ``users.language`` — aus einer alten Zeile, aus einem
    Migrationsfehler — darf keine Seite abräumen. Beim **Schreiben** ist das
    anders, siehe ``test_unbekannte_sprache_wird_abgelehnt``.
    """
    assert i18n.normalize("kl") == "de"
    assert i18n.normalize(None) == "de"
    assert i18n.t("nav.report", "kl") == i18n.t("nav.report", "de")


# --------------------------------------------------------------------------- #
# Auswertung
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("lang", "label"), [("de", "Juli 2026"), ("en", "July 2026"), ("es", "julio de 2026")]
)
def test_periodenbeschriftung_je_sprache(lang: str, label: str) -> None:
    """Spanisch setzt ein „de" zwischen Monat und Jahr.

    Genau deshalb ist die Beschriftung eine Vorlage im Katalog und kein
    f-String im Service.
    """
    period = reporting.resolve_period("month", "2026-07", now=None, lang=lang)
    assert period.label == label


def test_jahresbeschriftung_je_sprache() -> None:
    assert reporting.resolve_period("year", "2026", lang="en").label == "Year 2026"
    assert reporting.resolve_period("year", "2026", lang="es").label == "Año 2026"


async def test_ringbeschriftungen_folgen_der_sprache(
    session: AsyncSession, client: AsyncClient
) -> None:
    """Die Eimer, die die Auswertung selbst erfindet, sind Oberfläche.

    Die Kategorien daneben nicht — die kommen aus der Datenbank und bleiben
    stehen, wie ein Mensch sie getippt hat. Beides in einem Test, weil genau
    diese Grenze der Punkt ist.
    """
    await client.post(
        "/api/expenses",
        json={
            "merchant": "Rewe",
            "amount_cents": -1000,
            "category": "Lebensmittel",
            "payment_method": "girocard",
        },
        headers=AUTH,
    )
    await client.post(
        "/api/expenses",
        json={"merchant": "Rewe", "amount_cents": -500, "payment_method": "girocard"},
        headers=AUTH,
    )

    from tests.conftest import owner_id

    uid = await owner_id(session)
    report = await reporting.build_report(session, uid, lang="en")
    labels = [s.label for s in report.categories]

    assert "Lebensmittel" in labels, "Kategorien sind Daten und werden nicht übersetzt"
    assert "no category" in labels, "die Eimer der Auswertung sind Oberfläche"


# --------------------------------------------------------------------------- #
# Die Seiten
# --------------------------------------------------------------------------- #

PAGES = ["/", "/buchungen", "/geteilt", "/neu", "/pruefen", "/abos", "/einstellungen"]


@pytest.mark.parametrize("lang", i18n.LANGUAGES)
@pytest.mark.parametrize("page", PAGES)
async def test_jede_seite_rendert_in_jeder_sprache(
    web_client: AsyncClient, session: AsyncSession, lang: str, page: str
) -> None:
    """Rendern, nicht nur antworten.

    Ein fehlender Kontextwert oder ein Filter, der die Sprache nicht kennt,
    zeigt sich als 500 beim Rendern — und zwar nur in der Sprache, in der
    niemand testet.
    """
    from app.services import users as user_service

    user = await user_service.by_handle(session, TEST_HANDLE)
    await user_service.set_language(session, user, lang)

    res = await web_client.get(page)
    assert res.status_code == 200, res.text
    assert f'<html lang="{i18n.html_lang(lang)}">' in res.text


@pytest.mark.parametrize("lang", i18n.LANGUAGES)
async def test_navigation_steht_in_der_gewaehlten_sprache(
    web_client: AsyncClient, session: AsyncSession, lang: str
) -> None:
    from app.services import users as user_service

    user = await user_service.by_handle(session, TEST_HANDLE)
    await user_service.set_language(session, user, lang)

    body = (await web_client.get("/buchungen")).text
    assert i18n.t("nav.review", lang) in body
    assert i18n.t("transactions.title", lang) in body


async def test_anmeldeseite_folgt_dem_browser(client: AsyncClient) -> None:
    """Die einzige Seite ohne Konto, also die einzige mit Header-Aushandlung."""
    res = await client.get("/login", headers={"Accept-Language": "es-ES,es;q=0.9"})
    assert res.status_code == 200
    assert i18n.t("login.submit", "es") in res.text
    assert '<html lang="es-ES">' in res.text


async def test_ohne_header_bleibt_die_anmeldeseite_deutsch(client: AsyncClient) -> None:
    res = await client.get("/login")
    assert i18n.t("login.submit", "de") in res.text


async def test_js_katalog_liegt_im_markup(web_client: AsyncClient) -> None:
    """Die Texte für JS werden serverseitig mitgeliefert, nicht nachgeladen.

    Ein zweiter Lesepfad für Beschriftungen wäre genau die Doppelung, die
    diese App an jeder anderen Stelle vermeidet.
    """
    body = (await web_client.get("/buchungen")).text
    assert "window.I18N" in body
    assert "session_expired" in body
    # Und der Serverteil des Katalogs bleibt drin: nur "js." geht hinaus.
    assert "error.receipt_not_found" not in body


# --------------------------------------------------------------------------- #
# Umschalten
# --------------------------------------------------------------------------- #


async def test_sprache_umstellen_wirkt_auf_die_oberflaeche(
    web_client: AsyncClient,
) -> None:
    assert i18n.t("nav.report", "de") in (await web_client.get("/buchungen")).text

    res = await web_client.post("/api/me/language", json={"language": "en"})
    assert res.status_code == 200
    assert res.json()["language"] == "en"

    body = (await web_client.get("/buchungen")).text
    # Gegen den Linktext und nicht gegen das ganze Dokument: „Auswertung"
    # steht auch in einem CSS-Kommentar in base.html, und der ist kein Label.
    assert f'>{i18n.t("nav.report", "en")}</a>' in body
    assert f'>{i18n.t("nav.report", "de")}</a>' not in body


async def test_unbekannte_sprache_wird_abgelehnt(client: AsyncClient) -> None:
    """Beim Schreiben wird geprüft, anders als beim Lesen.

    Eine Auswahl, die stumm etwas anderes speichert, als sie anzeigt, ist
    schlimmer als eine Fehlermeldung.
    """
    res = await client.post("/api/me/language", json={"language": "kl"}, headers=AUTH)
    assert res.status_code == 422


async def test_die_sprache_haengt_am_konto_nicht_am_browser(
    web_client: AsyncClient,
) -> None:
    """Ein Accept-Language-Header überstimmt die Wahl des Benutzers nicht.

    Sonst spränge die Oberfläche um, sobald dieselbe Person den Browser
    wechselt — und die Einstellung wäre unerklärlich wirkungslos.
    """
    await web_client.post("/api/me/language", json={"language": "es"})

    body = (await web_client.get("/buchungen", headers={"Accept-Language": "en-US"})).text
    assert i18n.t("nav.report", "es") in body


# --------------------------------------------------------------------------- #
# Fehlermeldungen der API
# --------------------------------------------------------------------------- #


async def test_fehlermeldung_folgt_der_sprache_des_kontos(
    client: AsyncClient, session: AsyncSession
) -> None:
    from app.services import users as user_service

    user = await user_service.by_handle(session, TEST_HANDLE)
    await user_service.set_language(session, user, "es")

    res = await client.get(
        "/api/receipts/00000000-0000-0000-0000-000000000000/image", headers=AUTH
    )
    assert res.status_code == 404
    assert res.json()["detail"] == i18n.t("error.receipt_not_found", "es")


async def test_summenfehler_kommt_uebersetzt_zurueck(
    client: AsyncClient, session: AsyncSession
) -> None:
    """Die 422 der Summenklammer ist die Meldung, die man am häufigsten sieht.

    Sie trägt Zahlen — deshalb steht sie im Katalog als Vorlage und nicht als
    fertiger Satz im Service.
    """
    from app.services import users as user_service

    user = await user_service.by_handle(session, TEST_HANDLE)
    await user_service.set_language(session, user, "en")

    upload = await client.post(
        "/api/receipts",
        files={"file": ("bon.png", b"\x89PNG\r\n\x1a\n" + b"0" * 32, "image/png")},
        headers=AUTH,
    )
    attachment_id = upload.json()["attachments"][0]["id"]

    res = await client.post(
        f"/api/receipts/{attachment_id}/booking",
        json={
            "merchant": "Rewe",
            "amount_cents": -1000,
            "payment_method": "girocard",
            "line_items": [{"name": "Brot", "total_cents": -900, "position": 0}],
        },
        headers=AUTH,
    )
    assert res.status_code == 422
    assert res.json()["detail"] == i18n.t(
        "error.sum_mismatch", "en", actual=-900, expected=-1000, difference=100
    )


async def test_401_folgt_dem_browser(client: AsyncClient) -> None:
    """Ohne Anmeldung gibt es kein Konto und damit keine Kontosprache."""
    res = await client.get("/api/expenses", headers={"Accept-Language": "es-ES"})
    assert res.status_code == 401
    assert res.json()["detail"] == i18n.t("error.not_authenticated", "es")


async def test_doppeltes_teilen_meldet_uebersetzt(
    client: AsyncClient, session: AsyncSession
) -> None:
    """Der Zweig hinter einem ``rollback()``.

    Er ist der Grund für ``CurrentLanguage``: nach dem Rollback ist die
    Benutzerzeile abgelaufen, und ein Zugriff auf ``user.language`` wollte sie
    nachladen — mitten im Bauen einer Fehlermeldung, in einer async-Session.
    """
    from app.services import users as user_service
    from tests.conftest import OTHER_HANDLE

    user = await user_service.by_handle(session, TEST_HANDLE)
    await user_service.set_language(session, user, "es")
    other = await user_service.by_handle(session, OTHER_HANDLE)

    tx = (
        await client.post(
            "/api/expenses",
            json={"merchant": "Rewe", "amount_cents": -2000, "payment_method": "girocard"},
            headers=AUTH,
        )
    ).json()

    body = {"counterpart_public_id": other.public_id}
    assert (
        await client.post(f"/api/expenses/{tx['id']}/share", json=body, headers=AUTH)
    ).status_code == 201

    zweiter = await client.post(f"/api/expenses/{tx['id']}/share", json=body, headers=AUTH)
    assert zweiter.status_code == 409
    assert zweiter.json()["detail"] == i18n.t("error.share_duplicate", "es")
