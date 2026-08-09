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
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import text

from app.api.deps import SessionDep
from app.models.user import UNUSABLE_PASSWORD, User
from app.money import format_cents, format_percent, format_qty
from app.services import aliases as alias_service
from app.services import categories as category_service
from app.services import expenses as expense_service
from app.services import receipts as receipt_service
from app.services import reporting as reporting_service
from app.services import sessions as session_service
from app.services import shares as share_service

log = logging.getLogger(__name__)

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATE_DIR))
templates.env.filters["cents"] = format_cents
templates.env.filters["qty"] = format_qty
templates.env.filters["pct"] = format_percent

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


async def require_session(request: Request, session: SessionDep) -> User:
    """Der angemeldete Benutzer einer HTML-Seite.

    Bewusst **nur** das Cookie, kein Bearer-Token: die HTML-Seiten sind für
    Browser da. Ein Token im Query-String oder Header brächte hier nichts und
    lüde nur dazu ein, ihn in eine URL zu schreiben, wo er im Verlauf und in
    Logs landet.
    """
    user = await session_service.resolve(
        session, request.cookies.get(session_service.COOKIE_NAME)
    )
    if user is None:
        target = request.url.path
        if request.url.query:
            target = f"{target}?{request.url.query}"
        raise LoginRedirect(target)
    return user


CurrentWebUser = Annotated[User, Depends(require_session)]


def _context(request: Request, user: User, page: str, **extra: object) -> dict[str, object]:
    """Gemeinsamer Template-Kontext.

    ``user`` steht auf jeder Seite zur Verfügung, weil die Kopfzeile den
    Anzeigenamen und das Einstellungen-Fenster die Benutzer-ID braucht.
    """
    return {"user": user, "page": page, **extra}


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

    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={"next": _safe_next(next), "page": "login"},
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
    report = await reporting_service.build_report(session, user.id, kind=kind, key=p)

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
            report_tz=reporting_service.REPORT_TZ_NAME,
            LABEL_NO_ITEMS=reporting_service.LABEL_NO_ITEMS,
            LABEL_NO_GROUP=reporting_service.LABEL_NO_GROUP,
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
    transactions = await expense_service.recent_expenses(session, user.id, limit=INDEX_LIMIT)
    # Welche davon geteilt sind — ein SELECT für die ganze Liste, damit die
    # Markierung nicht pro Zeile nachfragt.
    shared = await share_service.shared_transaction_ids(session, user.id)
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context=_context(
            request,
            user,
            "buchungen",
            transactions=transactions,
            shared_ids=shared,
            recent_counterparts=await share_service.recent_counterparts(session, user.id),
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

    Der API-Token wird **nicht** ins Markup gerendert, obwohl die Seite hinter
    der Anmeldung liegt. Er kommt per ``fetch`` von ``/api/me``, sobald man
    „anzeigen" drückt. Zwei Gründe: er steht damit nicht im Quelltext der
    Seite, den ein Browser cachen und ein Screenshot mitnehmen kann, und die
    Seite lässt sich vorzeigen, ohne das Geheimnis mitzuzeigen.

    Die **Benutzer-ID** steht dagegen direkt da — sie ist zum Weitergeben
    gedacht und kein Geheimnis.
    """
    rows = await session_service.list_for(session, user)
    raw = request.cookies.get(session_service.COOKIE_NAME)

    return templates.TemplateResponse(
        request=request,
        name="einstellungen.html",
        context=_context(
            request,
            user,
            "einstellungen",
            sessions=[(row, session_service.is_current(row, raw)) for row in rows],
            # Als Boolean, nicht als Hash-Vergleich im Template: der Hash hat
            # in der Präsentationsschicht nichts verloren, auch nicht zum
            # Vergleichen.
            has_password=user.password_hash != UNUSABLE_PASSWORD,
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
    return templates.TemplateResponse(
        request=request,
        name="erfassen.html",
        context=_context(
            request,
            user,
            "neu",
            transaction_categories=await category_service.transaction_categories(session),
            merchant_categories=category_service.MERCHANT_CATEGORIES,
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
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Beleg nicht gefunden")

    booked = await receipt_service.booked_transaction(session, attachment)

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
            # app/services/categories.py.
            transaction_categories=await category_service.transaction_categories(session),
            merchant_categories=category_service.MERCHANT_CATEGORIES,
            recent_counterparts=await share_service.recent_counterparts(session, user.id),
        ),
    )


def login_redirect_response(exc: LoginRedirect) -> RedirectResponse:
    """303 auf die Anmeldeseite, mit dem ursprünglichen Ziel im Gepäck."""
    return RedirectResponse(
        url=f"/login?next={quote(exc.next_url, safe='')}",
        status_code=status.HTTP_303_SEE_OTHER,
    )
