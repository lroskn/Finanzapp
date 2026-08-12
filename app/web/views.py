"""HTML-Seiten. Alle außer ``/login`` und ``/health`` brauchen eine Sitzung.

Die Seiten liefern weiterhin **nur Markup** aus. Geschrieben wird ausschließlich
über ``/api/*``; was sich geändert hat, ist der Ausweis: statt eines Tokens aus
dem ``localStorage`` schickt der Browser jetzt sein Sitzungscookie mit. Damit
verschwindet der Token aus dem JS — er ist ab sofort nur noch das, wofür er
gedacht war: der Ausweis für Dinge ohne Browser (iPhone-Shortcuts).

Der Guard sitzt in ``require_session``. Er wirft **keine** 401, sondern leitet
auf ``/login?next=…`` um: eine 401 im Browser ist eine leere weiße Seite.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Annotated
from urllib.parse import quote
from zoneinfo import ZoneInfo

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Request,
    Response,
    status,
)
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from jinja2 import pass_context
from sqlalchemy import text

from app import i18n
from app.api.deps import SessionDep
from app.models.user import UNUSABLE_PASSWORD, User
from app.money import format_cents, format_percent, format_qty
from app.services import aliases as alias_service
from app.services import categories as category_service
from app.services import ledger as ledger_service
from app.services import payment_methods as payment_service
from app.services import receipts as receipt_service
from app.services import reporting as reporting_service
from app.services import sessions as session_service
from app.services import shares as share_service
from app.services import subscriptions as subscription_service
from app.services import themes as theme_service
from app.services import timezones as timezone_service

log = logging.getLogger(__name__)

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATE_DIR))


# Filter und ``t()`` holen sich die Sprache aus dem Template-Kontext, statt sie
# als Argument durchgereicht zu bekommen. Der Grund ist Vollständigkeit: ein
# ``{{ betrag | cents }}``, das irgendwo ohne Sprache steht, wäre auf einer
# englischen Seite still deutsch formatiert und fiele erst jemandem auf, der
# genau hinsieht. So kann es das nicht geben — es gibt keinen Aufrufweg ohne
# Sprache. ``lang`` setzt ``_context()`` auf jeder Seite.
@pass_context
def _lang(ctx: dict[str, object]) -> str:
    return str(ctx.get("lang", i18n.DEFAULT_LANGUAGE))


@pass_context
def _t(ctx: dict[str, object], key: str, **params: object) -> str:
    return i18n.t(key, _lang(ctx), **params)


@pass_context
def _cents(ctx: dict[str, object], cents: int, currency: str = "EUR") -> str:
    return format_cents(cents, currency, _lang(ctx))


@pass_context
def _qty(ctx: dict[str, object], qty: object, empty: str = "—") -> str:
    return format_qty(qty, empty, _lang(ctx))  # type: ignore[arg-type]


@pass_context
def _pct(ctx: dict[str, object], share: object) -> str:
    return format_percent(share, _lang(ctx))  # type: ignore[arg-type]


@pass_context
def _zahlart(ctx: dict[str, object], value: object, empty: str = "—") -> str:
    """Schlüssel → Beschriftung. Unbekanntes geht roh durch.

    Der Filter ist der einzige Weg, auf dem ``payment_method`` in eine Seite
    kommt. Ein ``{{ t('payment.' ~ key) }}`` im Template hätte dasselbe getan
    und wäre an ``tests/test_i18n.py`` vorbeigelaufen: der Schlüssel-Scanner
    dort sieht nur literale Strings.
    """
    return payment_service.label(value if isinstance(value, str) else None, _lang(ctx), empty)


@pass_context
def _thema(ctx: dict[str, object], key: object) -> str:
    """Themenschlüssel → Beschriftung.

    Als Filter und nicht als ``t('theme.' ~ key)`` im Template, aus demselben
    Grund wie bei ``zahlart``: der Schlüssel-Scanner in ``tests/test_i18n.py``
    sieht nur literale Strings und hielte ``theme.`` für einen fehlenden
    Eintrag. ``tests/test_themes.py`` prüft die Vollständigkeit selbst.
    """
    return i18n.t(f"theme.{theme_service.normalize(str(key))}", _lang(ctx))


@pass_context
def _tz(ctx: dict[str, object]) -> ZoneInfo:
    """Die Zone des angemeldeten Benutzers, aus dem Template-Kontext.

    Denselben Weg wie ``_lang`` und aus demselben Grund: ein Zeitstempel, der
    irgendwo ohne Zone formatiert wird, stünde still in UTC da und fiele erst
    jemandem auf, der nachrechnet. So kann es das nicht geben — ``_context()``
    setzt ``tz`` auf jeder Seite.
    """
    return timezone_service.zone(str(ctx.get("tz", timezone_service.DEFAULT_TIMEZONE)))


def _local(value: object, tz: ZoneInfo) -> object:
    """Einen aware Zeitstempel in die Zone drehen. Ein ``date`` bleibt, was es ist.

    Die Filter bekommen beides: ``booked_at`` ist ein ``datetime``,
    ``starts_on`` eines Abos ein ``date``. Ein Datum ohne Uhrzeit hat keine
    Zone und darf auch keine bekommen — sonst wanderte ein Fälligkeitstag je
    nach Kontoeinstellung um einen Tag.
    """
    if isinstance(value, datetime):
        return value.astimezone(tz)
    return value


@pass_context
def _date(ctx: dict[str, object], value: object) -> str:
    return i18n.format_date(_local(value, _tz(ctx)), _lang(ctx))  # type: ignore[arg-type]


@pass_context
def _datetime(ctx: dict[str, object], value: object) -> str:
    return i18n.format_datetime(_local(value, _tz(ctx)), _lang(ctx))  # type: ignore[arg-type]


templates.env.filters["cents"] = _cents
templates.env.filters["qty"] = _qty
templates.env.filters["pct"] = _pct
# Datum und Uhrzeit liefen bisher über strftime im Template. Das ging, solange
# es genau eine Schreibweise gab; mit drei Sprachen wären es drei Muster an
# jeder einzelnen Stelle.
templates.env.filters["datum"] = _date
templates.env.filters["zeitpunkt"] = _datetime
templates.env.filters["zahlart"] = _zahlart
templates.env.filters["thema"] = _thema
templates.env.globals["t"] = _t
# Die Zahlartenliste als Global statt als Kontextwert: sie hängt an keinem
# Benutzer und an keiner Abfrage, und _zahlarten.html wird von vier Seiten
# eingebunden — vier Handler, die sie mitgeben müssten, wären vier Stellen,
# an denen sie fehlen kann.
templates.env.globals["ZAHLARTEN"] = payment_service.PAYMENT_METHODS
templates.env.globals["ZAHLARTEN_BELEG"] = payment_service.RECEIPT_PAYMENT_METHODS

router = APIRouter(tags=["public"])

INDEX_LIMIT = 50

# Die URL spricht deutsch wie /neu und /pruefen, der Code englisch wie überall
# sonst. Übersetzt wird an genau dieser Stelle und nirgends sonst.
PERIOD_KINDS = {"jahr": reporting_service.KIND_YEAR, "monat": reporting_service.KIND_MONTH}


class LoginRedirect(Exception):
    """Signal aus der Dependency: hier muss angemeldet werden.

    Eine Exception statt eines direkten ``RedirectResponse``, weil eine
    Dependency keinen Response zurückgeben kann — der Handler in ``main.py``
    macht daraus die 303.
    """

    def __init__(self, next_url: str) -> None:
        self.next_url = next_url
        super().__init__(next_url)


async def require_session(
    request: Request, session: SessionDep, background_tasks: BackgroundTasks
) -> User:
    """Der angemeldete Benutzer einer HTML-Seite.

    Bewusst **nur** das Cookie, kein Bearer-Token: die HTML-Seiten sind für
    Browser da. Ein Token im Query-String oder Header brächte hier nichts und
    lüde nur dazu ein, ihn in eine URL zu schreiben, wo er im Verlauf und in
    Logs landet.

    Hier hängt außerdem der **Nachhol-Lauf der Abos**. Es gibt in dieser App
    keinen Scheduler, und es braucht auch keinen: die Fälligkeiten sind
    abgeleitet und ihre Schlüssel eindeutig, also holt der nächste Seitenaufruf
    nach, was liegengeblieben ist — auch nach drei Tagen ohne Strom, korrekt
    datiert. Der Lauf steht an der Dependency und nicht in den einzelnen
    Handlern, damit eine neue Seite ihn nicht vergessen kann; er läuft als
    BackgroundTask **nach** der Antwort, wie die Beleg-Retention, und
    verzögert damit keine Seite.
    """
    user = await session_service.resolve(
        session, request.cookies.get(session_service.COOKIE_NAME)
    )
    if user is None:
        target = request.url.path
        if request.url.query:
            target = f"{target}?{request.url.query}"
        raise LoginRedirect(target)

    background_tasks.add_task(subscription_service.catch_up_task, user.id, user.timezone)
    return user


CurrentWebUser = Annotated[User, Depends(require_session)]


def _context(request: Request, user: User, page: str, **extra: object) -> dict[str, object]:
    """Gemeinsamer Template-Kontext.

    ``user`` steht auf jeder Seite zur Verfügung, weil die Kopfzeile den
    Anzeigenamen und das Einstellungen-Fenster die Benutzer-ID braucht.

    ``lang`` steht **hier** und nicht in den einzelnen Handlern: davon hängen
    ``t()`` und alle Formatfilter ab, und eine Seite, die es zu setzen vergäße,
    wäre still deutsch. Über diesen einen Weg kann das nicht passieren.
    """
    return {
        "user": user,
        "page": page,
        "lang": i18n.normalize(user.language),
        # Wie ``lang``: hier und nicht in den Handlern, damit es keinen
        # Renderweg ohne Zone gibt. Die Datums- und Zeitfilter holen sie von
        # hier, eine Seite ohne sie stünde still in UTC da.
        "tz": timezone_service.normalize(user.timezone),
        # Die Farbwelt. Steht im Kontext und nicht als Global, weil sie am
        # Konto hängt — und normalisiert, damit ein unbekannter Wert die Seite
        # in der Standardfarbe zeigt statt ein data-theme zu setzen, zu dem es
        # keine Palette gibt.
        "theme": theme_service.normalize(user.theme),
        "html_lang": i18n.html_lang(user.language),
        # Der JS-Teil des Katalogs, den base.html als JSON ins Markup legt.
        "js_messages": i18n.catalog_for(user.language, "js."),
        "number_format": i18n.number_format(user.language),
        **extra,
    }


@router.get("/health", summary="Liveness inklusive DB-Ping")
async def health(session: SessionDep, response: Response) -> dict[str, str]:
    """Fragt die Datenbank tatsächlich an.

    Offen wie bisher: ein Health-Check hinter einer Anmeldung ist für jeden
    Aufrufer nutzlos, der ihn braucht. Er verrät nichts über Daten.
    """
    try:
        await session.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 - Ursache ist hier egal, Zustand nicht
        log.warning("Health-Check fehlgeschlagen: %s", exc)
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "degraded", "database": "unreachable"}

    return {"status": "ok", "database": "ok"}


@router.get(
    "/login",
    response_class=HTMLResponse,
    include_in_schema=False,
    summary="Anmeldeformular",
)
async def login_page(request: Request, session: SessionDep, next: str = "/") -> Response:
    """Offen, sonst käme man nie hinein.

    Wer bereits angemeldet ist, wird durchgereicht — ein Anmeldeformular für
    jemanden, der angemeldet ist, ist nur verwirrend.
    """
    user = await session_service.resolve(
        session, request.cookies.get(session_service.COOKIE_NAME)
    )
    if user is not None:
        return RedirectResponse(url=_safe_next(next), status_code=status.HTTP_303_SEE_OTHER)

    # Die einzige Seite ohne angemeldeten Benutzer und damit die einzige, auf
    # der der Browser entscheidet. Sobald jemand ein Konto hat, gilt
    # ``users.language`` — sonst spränge die Oberfläche um, wenn dieselbe
    # Person den Browser wechselt.
    lang = i18n.negotiate(request.headers.get("accept-language"))
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={
            "next": _safe_next(next),
            "page": "login",
            "lang": lang,
            "html_lang": i18n.html_lang(lang),
            "js_messages": i18n.catalog_for(lang, "js."),
            "number_format": i18n.number_format(lang),
        },
    )


def _safe_next(value: str | None) -> str:
    """Nur seiteninterne Ziele zulassen.

    Ein ``?next=https://…`` machte aus der Anmeldeseite eine offene
    Weiterleitung — die klassische Phishing-Brücke: der Link zeigt auf den
    eigenen Host und landet woanders. ``//host`` zählt dabei als extern,
    deshalb die zweite Bedingung.
    """
    if not value or not value.startswith("/") or value.startswith("//"):
        return "/"
    return value


@router.get(
    "/",
    response_class=HTMLResponse,
    include_in_schema=False,
    summary="Einnahmen und Ausgaben nach Monat und Jahr",
)
async def auswertung(
    request: Request,
    session: SessionDep,
    user: CurrentWebUser,
    zeitraum: str = "monat",
    p: str | None = None,
) -> HTMLResponse:
    """Startseite. Zeigt ausschließlich die eigenen Buchungen.

    Unbrauchbare Parameter fallen still auf den laufenden Monat zurück; ein 422
    für ein vertipptes ``?p=`` hälfe niemandem. Gerechnet wird in
    ``app/services/reporting.py`` — hier steht keine Businesslogik.
    """
    kind = PERIOD_KINDS.get(zeitraum.lower(), reporting_service.KIND_MONTH)
    report = await reporting_service.build_report(
        session, user.id, kind=kind, key=p, lang=user.language, tz_name=user.timezone
    )

    return templates.TemplateResponse(
        request=request,
        name="auswertung.html",
        context=_context(
            request,
            user,
            "auswertung",
            report=report,
            # Zurück in die URL-Sprache, damit die Blätter-Links den gewählten
            # Zeitraum behalten.
            zeitraum="jahr" if report.period.kind == reporting_service.KIND_YEAR else "monat",
            ring_circumference=round(reporting_service.RING_CIRCUMFERENCE, 2),
            # Steht unter den Tabellen: „Monatsgrenzen in <Zone>". Kommt aus
            # der Periode und nicht aus der Konstante — sonst behauptete die
            # Fußnote Europe/Berlin, während die Balken anders gruppiert sind.
            report_tz=report.period.tz_name,
        ),
    )


@router.get("/auswertung", include_in_schema=False, summary="Alte Adresse der Auswertung")
async def auswertung_alt(request: Request) -> RedirectResponse:
    """Die Auswertung ist die Startseite; ``/auswertung`` bleibt als Umleitung.

    Nur für Lesezeichen aus der Zeit davor. 307 und nicht 301, weil ein
    permanenter Redirect im Browser-Cache klebt und eine spätere Rückkehr zur
    alten Aufteilung nur noch mit Cache-Löschen zu sehen wäre.
    """
    query = request.url.query
    return RedirectResponse(url=("/?" + query) if query else "/", status_code=307)


@router.get(
    "/buchungen",
    response_class=HTMLResponse,
    include_in_schema=False,
    summary="Übersicht der letzten Buchungen",
)
async def buchungen(
    request: Request, session: SessionDep, user: CurrentWebUser
) -> HTMLResponse:
    """Eigene Buchungen **und** übernommene Anteile, in einer Liste.

    Die Zeilen kommen fertig aus ``app/services/ledger.py`` — mit dem Betrag,
    der auf den Betrachter entfällt, den Elementen, die ihn angehen, und der
    Auskunft, was sich an einer Zeile ändern lässt. Die Seite entscheidet
    nichts davon selbst; sie zeigt an.

    Das Kategorienvokabular ist für den Bearbeiten-Dialog dabei — dieselbe
    Liste wie auf ``/neu``, damit eine Korrektur nicht in einem zweiten,
    ärmeren Vorschlagsfeld landet.
    """
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context=_context(
            request,
            user,
            "buchungen",
            rows=await ledger_service.recent_rows(session, user.id, limit=INDEX_LIMIT),
            recent_counterparts=await share_service.recent_counterparts(session, user.id),
            transaction_categories=await category_service.transaction_categories(session, user.id),
        ),
    )


@router.get(
    "/geteilt",
    response_class=HTMLResponse,
    include_in_schema=False,
    summary="Geteilte Kosten und offene Salden",
)
async def geteilt(
    request: Request, session: SessionDep, user: CurrentWebUser
) -> HTMLResponse:
    """Wer wem was schuldet.

    Serverseitig gerendert wie alles andere: die Beträge sind Geld, und Geld
    wird laut Konvention im Template formatiert, nicht in JS.
    """
    balances = await share_service.balances(session, user.id)
    open_shares = await share_service.list_for_user(session, user.id, settled=False)
    settled_shares = await share_service.list_for_user(
        session, user.id, settled=True, limit=25
    )

    return templates.TemplateResponse(
        request=request,
        name="geteilt.html",
        context=_context(
            request,
            user,
            "geteilt",
            balances=balances,
            open_shares=open_shares,
            settled_shares=settled_shares,
        ),
    )


async def _einstellungen_context(
    request: Request, session: SessionDep, user: User, **extra: object
) -> dict[str, object]:
    """Der Kontext der Einstellungen — für die Seite und für das Fenster.

    Beide Wege rendern dasselbe Teilstück und brauchen deshalb dieselben Daten.
    Sie hier einmal zu bauen ist der Grund, warum das Fenster nicht irgendwann
    eine Sitzungsliste zeigt, die anders zustande kommt als die auf der Seite.
    """
    rows = await session_service.list_for(session, user)
    raw = request.cookies.get(session_service.COOKIE_NAME)

    return _context(
        request,
        user,
        "einstellungen",
        sessions=[(row, session_service.is_current(row, raw)) for row in rows],
        # Als Boolean, nicht als Hash-Vergleich im Template: der Hash hat
        # in der Präsentationsschicht nichts verloren, auch nicht zum
        # Vergleichen.
        has_password=user.password_hash != UNUSABLE_PASSWORD,
        languages=[(code, i18n.LANGUAGE_LABELS[code]) for code in i18n.LANGUAGES],
        # Die Handauswahl fürs Formular, nicht die ganze Zonendatenbank: gut
        # vierhundert Einträge sind eine Liste, in der niemand etwas findet.
        # Wer eine exotische Zone braucht, setzt sie über die API — das
        # Teilstück hängt einen so gesetzten Wert vorn an.
        timezones=timezone_service.COMMON_TIMEZONES,
        themes=theme_service.THEMES,
        **extra,
    )


@router.get(
    "/einstellungen",
    response_class=HTMLResponse,
    include_in_schema=False,
    summary="Eigenes Konto: Benutzer-ID, API-Token, Sitzungen",
)
async def einstellungen(
    request: Request, session: SessionDep, user: CurrentWebUser
) -> HTMLResponse:
    """Die Einstellungsseite.

    Der übliche Weg dorthin ist das Fenster über der aktuellen Seite; diese
    Adresse bleibt als Lesezeichenziel und als Fassung, die auch ohne
    JavaScript funktioniert.

    Der API-Token wird **nicht** ins Markup gerendert, obwohl die Seite hinter
    der Anmeldung liegt. Er kommt per ``fetch`` von ``/api/me``, sobald man
    „anzeigen" drückt. Zwei Gründe: er steht damit nicht im Quelltext der
    Seite, den ein Browser cachen und ein Screenshot mitnehmen kann, und die
    Seite lässt sich vorzeigen, ohne das Geheimnis mitzuzeigen.

    Die **Benutzer-ID** steht dagegen direkt da — sie ist zum Weitergeben
    gedacht und kein Geheimnis.
    """
    return templates.TemplateResponse(
        request=request,
        name="einstellungen.html",
        context=await _einstellungen_context(request, session, user),
    )


@router.get(
    "/einstellungen/inhalt",
    response_class=HTMLResponse,
    include_in_schema=False,
    summary="Die Einstellungen ohne Seitengerüst, für das Fenster",
)
async def einstellungen_inhalt(
    request: Request, session: SessionDep, user: CurrentWebUser
) -> HTMLResponse:
    """Dasselbe Teilstück ohne ``base.html``, für das Fenster in jeder Seite.

    Das ist **kein zweiter Lesepfad**: es rendert dieselbe Vorlage mit
    demselben Kontext wie die Seite, nur ohne Gerüst drumherum. Formatierung
    von Geld, Datum und Sprache bleibt damit im Template, wo sie laut
    Konvention hingehört — die Alternative wäre gewesen, die Einstellungen in
    JS aus JSON zusammenzusetzen, und damit hätte jede Beschriftung dieser
    Seite eine zweite Fassung bekommen.

    Die Überschrift ist hier ``h2``: das Teilstück hängt im Fenster in einer
    fremden Seite, die ihre eigene ``h1`` schon hat.
    """
    return templates.TemplateResponse(
        request=request,
        name="_einstellungen.html",
        context=await _einstellungen_context(request, session, user, heading="h2"),
    )


@router.get(
    "/abos",
    response_class=HTMLResponse,
    include_in_schema=False,
    summary="Abos verwalten",
)
async def abos(request: Request, session: SessionDep, user: CurrentWebUser) -> HTMLResponse:
    """Das Gitter der Abos, serverseitig gerendert.

    Kein zweiter Lesepfad: die Seite bekommt die Abos als Objekte und
    formatiert Geld und Datum über die Filter, wie überall. Geschrieben wird
    ausschließlich über ``/api/subscriptions`` — die HTML-Seiten bleiben
    Clients der eigenen API.

    Der Nachhol-Lauf hängt an ``require_session`` und ist beim Rendern dieser
    Seite noch **nicht** gelaufen (er ist ein BackgroundTask nach der Antwort).
    Deshalb steht an einem Abo mit offenen Fälligkeiten hier eine Zahl, die
    beim nächsten Aufruf verschwunden ist — genau die richtige Auskunft: sie
    sagt „das ist noch nicht gebucht", nicht „das fehlt für immer".
    """
    subs = await subscription_service.list_for_user(session, user.id)
    return templates.TemplateResponse(
        request=request,
        name="abos.html",
        context=_context(
            request,
            user,
            "abos",
            subs=subs,
            open_counts=await subscription_service.open_counts(
                session, user.id, subs, tz_name=user.timezone
            ),
            next_dues={
                s.id: subscription_service.next_due_for(s, tz_name=user.timezone) for s in subs
            },
            monthly=subscription_service.monthly_cents,
            # Gebunden statt roh durchgereicht: das Template ruft `running(sub)`
            # ohne Zone auf und bekäme sonst die Vorgabe statt der des Kontos.
            running=partial(subscription_service.is_running, tz_name=user.timezone),
            icon_letter=subscription_service.icon_letter,
            icon_hue=subscription_service.icon_hue,
            totals=subscription_service.monthly_totals(subs),
            transaction_categories=await category_service.transaction_categories(session, user.id),
            recent_counterparts=await share_service.recent_counterparts(session, user.id),
        ),
    )


@router.get(
    "/neu",
    response_class=HTMLResponse,
    include_in_schema=False,
    summary="Formular für Buchung und Belegupload",
)
async def neu(request: Request, session: SessionDep, user: CurrentWebUser) -> HTMLResponse:
    """Reines Formular. Angelegt wird ausschließlich über ``/api/*``.

    Die DB wird nur für das Kategorienvokabular gelesen — reine Anzeige, kein
    zweiter Schreibweg.
    """
    vokabular = await category_service.transaction_categories(session, user.id)
    return templates.TemplateResponse(
        request=request,
        name="erfassen.html",
        context=_context(
            request,
            user,
            "neu",
            transaction_categories=vokabular,
            merchant_categories=category_service.merchant_categories_for(vokabular),
            recent_counterparts=await share_service.recent_counterparts(session, user.id),
        ),
    )


@router.get(
    "/pruefen",
    response_class=HTMLResponse,
    include_in_schema=False,
    summary="Warteschlange der ungebuchten Belege",
)
async def pruefen(request: Request, session: SessionDep, user: CurrentWebUser) -> HTMLResponse:
    attachments = await receipt_service.unbooked(session, user.id, limit=INDEX_LIMIT)
    return templates.TemplateResponse(
        request=request,
        name="pruefen.html",
        context=_context(request, user, "pruefen", attachments=attachments),
    )


@router.get(
    "/pruefen/{attachment_id}",
    response_class=HTMLResponse,
    include_in_schema=False,
    summary="Einen Beleg prüfen und buchen",
)
async def pruefen_detail(
    request: Request, session: SessionDep, user: CurrentWebUser, attachment_id: uuid.UUID
) -> HTMLResponse:
    attachment = await receipt_service.find_by_id(session, attachment_id, user.id)
    if attachment is None:
        # Fremd und nicht vorhanden sind hier dasselbe — siehe _load_attachment
        # in app/api/receipts.py.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=i18n.t("error.receipt_not_found", user.language),
        )

    booked = await receipt_service.booked_transaction(session, attachment)
    vokabular = await category_service.transaction_categories(session, user.id)

    return templates.TemplateResponse(
        request=request,
        name="pruefen_detail.html",
        context=_context(
            request,
            user,
            "pruefen",
            attachment=attachment,
            booked=booked,
            # Füttert die datalist. Kein Pflichtvokabular, nur was schon da ist —
            # eine Kategorienverwaltung ist in CLAUDE.md ausdrücklich ausgeschlossen.
            # `categories` sind die **Warengruppen** der einzelnen Positionen (Käse).
            categories=await alias_service.known_categories(session),
            # …und das hier die **Kategorien** ganzer Buchungen (Lebensmittel).
            # Zwei Vokabulare, die nie ein Topf werden dürfen — Begründung in
            # app/services/categories.py. Dieses hier gehört seit Migration
            # 0010 **einem Benutzer**; der Händlervorschlag wird darauf
            # beschnitten, damit er nichts in die Daten trägt, was das Konto
            # nicht ohnehin führt.
            transaction_categories=vokabular,
            merchant_categories=category_service.merchant_categories_for(vokabular),
            recent_counterparts=await share_service.recent_counterparts(session, user.id),
        ),
    )


def login_redirect_response(exc: LoginRedirect) -> RedirectResponse:
    """303 auf die Anmeldeseite, mit dem ursprünglichen Ziel im Gepäck."""
    return RedirectResponse(
        url=f"/login?next={quote(exc.next_url, safe='')}",
        status_code=status.HTTP_303_SEE_OTHER,
    )
