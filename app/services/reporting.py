"""Auswertung: Aggregate über Buchungen für die Startseite ``/``.

Diese Schicht rechnet, das Template zeigt an. Alle Summen kommen aus **einem**
SQL-Aggregat pro Frage, nicht aus einer Schleife über geladene Buchungen — die
Seite soll auch bei ein paar tausend Zeilen in einem Wimpernschlag stehen.

Drei Festlegungen, die man kennen muss:

**Ausgaben sind hier positive Beträge.** In der DB ist eine Ausgabe negativ
(siehe CLAUDE.md), aber diese Seite beantwortet die Frage „wo geht das Geld
hin?", und dort ist ein Ring aus lauter Minuszeichen nur Lärm. Umgedreht wird
genau einmal, in den Aggregaten unten. Ein Wert, der trotzdem negativ ist,
bedeutet dann etwas: die Warengruppe hat unterm Strich Geld *zurückgebracht*
(Pfand, Coupon).

**Monate sind menschlich, nicht UTC.** ``booked_at`` ist UTC, aber eine Buchung
vom 1. März 00:30 Ortszeit gehört in den März und nicht in den Februar. Die
Periodengrenzen werden deshalb **lokal** gebildet und erst dann nach UTC
gedreht, und die Monatsbalken gruppieren über
``booked_at AT TIME ZONE '<zone>'``.

Welche Zone das ist, hängt seit August 2026 am Konto (``users.timezone``) und
reist in ``Period.tz_name`` mit — aus demselben Grund wie ``Period.lang``:
jedes Aggregat bekommt ohnehin die Periode. ``REPORT_TZ`` ist von der
Festlegung zum **Vorgabewert** geworden; wer diese Schicht ohne Zone aufruft,
bekommt weiter Europe/Berlin und damit das Verhalten von vorher.

**Die Saldokurve ist kumuliert, das Fenster ist die Periode.** Sie fängt beim
Stand *vor* der Periode an und endet am heutigen Tag, nicht am Monatsende —
eine waagerechte Linie über die restlichen zwei Wochen sähe aus wie „da kommt
nichts mehr" statt „das ist noch nicht passiert". Ihr letzter Punkt ist deshalb
genau ``cumulative_cents``, die große Zahl in der Ringmitte.

**Es wird nur eine Währung ausgewertet.** ``amount_cents`` über verschiedene
``currency``-Werte zu summieren ergäbe eine Zahl, die nichts bedeutet. Die
Leitwährung ist die mit den meisten Buchungen; alles andere steht als Hinweis
daneben statt still mitaddiert zu werden.

**Gerechnet wird über den Ledger, nicht über ``transactions``.** Wer die Hälfte
eines Einkaufs teilt, hat die Hälfte ausgegeben — und die andere Person die
andere Hälfte. Diese Sicht baut ``app/services/ledger.py`` als Subquery, und
sie steht hier überall dort, wo früher die Tabelle stand. Der Eigentümerfilter
steckt damit **im Ledger** und nicht mehr in ``_in_period``; das ist der einzige
Weg, auf dem eine Zahl dieser Seite entsteht.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from math import pi
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import i18n
from app.services import ledger, timezones

# Der **Vorgabewert** für die Auswertungszone, nicht mehr die Festlegung: die
# gewählte Zone steht in ``users.timezone`` und kommt über ``Period.tz_name``
# herein. Was bleibt, ist die alte Begründung — die Zeitzone entscheidet, in
# welchen Monat eine Buchung fällt, und zwei Fassungen davon wären zwei
# Wahrheiten. Deshalb hat auch ``subscriptions.py`` weiterhin keine eigene:
# es nimmt die Zone des Benutzers, sonst läge eine Abo-Buchung vom
# Monatsersten in der einen Ansicht im März und in der anderen im Februar.
REPORT_TZ_NAME = timezones.DEFAULT_TIMEZONE
REPORT_TZ = ZoneInfo(REPORT_TZ_NAME)

KIND_MONTH = "month"
KIND_YEAR = "year"

# Farbige Ringsegmente. Der Rest wird zu „Sonstiges" gebündelt — ein Ring mit
# zwanzig Segmenten ist Konfetti, und ab etwa sieben Farbklassen verschwimmen
# benachbarte ohnehin.
RING_SLOTS = 5
TOP_LIST_LIMIT = 5
MONTH_COUNT = 12

# Beschriftungen kommen aus ``app/i18n`` und nicht mehr als Konstanten von
# hier. Sie stehen ausnahmslos in Grafiken und Tabellen der Auswertung, also in
# der Oberfläche — und die spricht die Sprache des angemeldeten Benutzers.
#
# Die Sprache reist dafür in ``Period.lang`` mit, statt jede Hilfsfunktion um
# einen Parameter zu erweitern: alle Aggregate bekommen ohnehin die Periode,
# und ein zweiter Weg für dieselbe Information wäre genau die Stelle, an der
# eine Grafik irgendwann in einer anderen Sprache steht als die daneben.
#
# Es sind sieben: report.no_category, .no_group, .no_items, .unassigned,
# .other_bucket, .no_merchant und .today. Alles andere, was auf dieser Seite
# steht, ist entweder ein Wert aus der Datenbank (Kategorie, Warengruppe,
# Händler) oder eine Beschriftung im Template.

# Ringgeometrie. Kein Anzeigeformat, sondern Rechnerei — deshalb hier und nicht
# im Template: Jinja kann das, aber nicht lesbar.
RING_RADIUS = 60.0
RING_CIRCUMFERENCE = 2 * pi * RING_RADIUS
# 2 px Lücke in Hintergrundfarbe zwischen den Flächen. Trennt die Segmente, ohne
# ihnen einen Rahmen zu geben — ein Rahmen um jede Fläche macht den Ring laut.
RING_GAP = 2.0
RING_MIN_DASH = 1.0

# Geometrie der Saldokurve im Seitenkopf. Einheitenlos 0…100 in beiden Achsen:
# die Kurve wird mit ``preserveAspectRatio="none"`` über die Kopfzone gezogen und
# hat dort kein festes Seitenverhältnis. Die Strichbreite bleibt trotzdem rund,
# weil das SVG ``vector-effect="non-scaling-stroke"`` benutzt.
CURVE_WIDTH = 100.0
CURVE_HEIGHT = 100.0
# Luft über dem Hochpunkt — dort sitzt das „Heute"-Fähnchen am letzten Punkt.
CURVE_PAD_TOP = 16.0
# Deutlich mehr Luft unten: in diesem Streifen stehen die Datumsmarken, und
# darunter schieben sich die Karten in die Fläche. Die Linie darf dort nicht
# mehr hinlaufen, die *Fläche* schon — die ist an der Stelle längst ausgeblendet.
#
# Die 38 sind gegen die *kleinste* Bauhöhe gerechnet (10rem, siehe .head-chart):
# 38 % davon sind 61 px, und darin müssen die Datumsmarken (2rem vom unteren
# Rand, ~17 px hoch) und der Überstand der Karten (1,6rem) nebeneinander Platz
# haben. Wer eine der vier Zahlen ändert, prüft die anderen drei mit.
CURVE_PAD_BOTTOM = 38.0
# Die Datenpunkte lassen links und rechts einen Rand frei; Linie und Fläche
# laufen von dort waagerecht bis an den Blockrand weiter. Zwei Gründe: der
# Endpunkt-Kreis braucht Platz, sonst hinge er halb außerhalb, und eine Kurve,
# die exakt an der Kante aufhört, sieht abgeschnitten statt angeschnitten aus.
CURVE_INSET_X = 3.0
# Mehr Datumsmarken werden auf einem Telefon zu Konfetti.
CURVE_MAX_TICKS = 6

_HUNDRED = Decimal(100)


@dataclass(frozen=True)
class Period:
    """Der ausgewertete Zeitraum, in Berliner Zeit abgesteckt, in UTC begrenzt."""

    kind: str
    key: str
    label: str
    start: datetime
    end: datetime
    prev_key: str
    # ``None`` heißt: die nächste Periode hat noch nicht angefangen. Ein Knopf,
    # der in einen garantiert leeren Monat blättert, ist nur eine Sackgasse.
    next_key: str | None
    # Angefangene Tage der Periode, für „Ø pro Tag". Im laufenden Monat sind das
    # die bisherigen — durch 31 zu teilen, wenn erst der 3. ist, wäre Unsinn.
    elapsed_days: int
    # Die Sprache, in der die Beschriftungen dieses Berichts gebaut werden. Sie
    # hängt an der Periode, weil jedes Aggregat sie ohnehin bekommt — siehe
    # LABEL_KEYS oben.
    lang: str = i18n.DEFAULT_LANGUAGE
    # Die Zeitzone, in der die Grenzen dieser Periode abgesteckt sind, und in
    # der die Monatsbalken gruppieren. Sie reist aus demselben Grund hier mit
    # wie ``lang``: jedes Aggregat bekommt ohnehin die Periode, und ein zweiter
    # Weg für dieselbe Information wäre genau die Stelle, an der ein Balken
    # eine andere Monatsgrenze benutzt als die Zahl daneben.
    #
    # Bis August 2026 war das die Konstante REPORT_TZ. Sie ist jetzt der
    # Vorgabewert; die gewählte Zone steht in ``users.timezone``.
    tz_name: str = REPORT_TZ_NAME

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.tz_name)


@dataclass(frozen=True)
class Rank:
    """Eine Zeile in einer Rangliste. ``cents`` ist die Ausgabe, positiv."""

    label: str
    cents: int
    count: int = 0


@dataclass(frozen=True)
class Slice:
    """Ein Ringsegment: eine Kategorie (oder „Sonstiges") mit ihrer Geometrie."""

    key: str
    label: str
    cents: int
    share: Decimal
    # CSS-Variable statt Hex: die Rampe steht einmal im Stylesheet und hat dort
    # ihre helle und ihre dunkle Fassung.
    color: str
    dash: float
    offset: float
    groups: tuple[Rank, ...]


@dataclass(frozen=True)
class MonthBar:
    key: str
    label: str
    income_cents: int
    expense_cents: int


@dataclass(frozen=True)
class CurvePoint:
    """Ein Stützpunkt der Saldokurve: ein Tag (Monatsmodus) oder ein Monat."""

    label: str
    # Ausgeschrieben für den Tabellenzwilling — „7." allein sagt dort nichts.
    long_label: str
    # Laufende Summe **aller** Buchungen bis einschließlich dieses Punktes, nicht
    # nur der Periode. Der letzte Punkt einer laufenden Periode ist deshalb genau
    # der „Saldo gesamt" aus der Ringmitte.
    saldo_cents: int
    delta_cents: int
    x: float
    y: float


@dataclass(frozen=True)
class CurveTick:
    """Eine Datumsmarke unter der Kurve. ``x`` ist Prozent der Blockbreite."""

    label: str
    x: float


@dataclass(frozen=True)
class SaldoCurve:
    """Der Saldoverlauf über die gewählte Periode, fertig als SVG-Geometrie.

    Der erste Punkt ist der Stand **vor** der Periode. Ohne ihn finge jede
    Kurve bei der ersten Buchung des Monats an und behauptete einen Sprung aus
    dem Nichts, den es nicht gab.
    """

    points: tuple[CurvePoint, ...]
    ticks: tuple[CurveTick, ...]
    min_cents: int
    max_cents: int
    # ``None``, wenn die Null gar nicht im dargestellten Bereich liegt. Eine
    # Nulllinie am unteren Rand zu zeichnen, wo in Wahrheit 1.200 € stehen, wäre
    # genau die Art stiller Falschaussage, die eine Grafik unbrauchbar macht.
    zero_y: float | None
    # „x,y x,y …" für <polyline> bzw. ein geschlossener Pfad für die Fläche.
    line: str
    area: str
    # Beschriftung des letzten Punktes: „Heute" in der laufenden Periode, sonst
    # der Tag bzw. Monat selbst. „Heute" auf dem 31. Juli wäre schlicht falsch.
    end_label: str

    @property
    def has_data(self) -> bool:
        # Zwei Punkte sind das Minimum für eine Linie; eine Kurve, die durchweg
        # auf null liegt, ist kein Verlauf, sondern eine leere Datenbank.
        return len(self.points) >= 2 and not (self.min_cents == 0 == self.max_cents)

    @property
    def view_box(self) -> str:
        return f"0 0 {CURVE_WIDTH:g} {CURVE_HEIGHT:g}"

    @property
    def end(self) -> CurvePoint | None:
        """Der letzte Punkt — dort sitzt der Markierungskreis."""
        return self.points[-1] if self.points else None

    @property
    def end_cents(self) -> int:
        return self.points[-1].saldo_cents if self.points else 0


@dataclass(frozen=True)
class Report:
    period: Period
    currency: str
    other_currencies: tuple[tuple[str, int], ...]

    income_cents: int
    expense_cents: int
    saldo_cents: int
    transaction_count: int

    # Saldo über *alle* je erfassten Buchungen — die große Zahl in der Mitte.
    # Ausdrücklich kein Kontostand: die App kennt nur, was hier erfasst wurde.
    cumulative_cents: int
    first_booked_at: datetime | None

    prev_expense_cents: int
    prev_income_cents: int
    categories: tuple[Slice, ...]
    months: tuple[MonthBar, ...]
    merchants: tuple[Rank, ...]
    groups: tuple[Rank, ...]
    saldo_curve: SaldoCurve

    @property
    def has_data(self) -> bool:
        return self.transaction_count > 0

    @property
    def month_peak_cents(self) -> int:
        """Der höchste Einzelbalken — der Maßstab der Monatsgrafik.

        Einnahmen und Ausgaben teilen ihn sich. Zwei Skalen in einem Bild
        erfinden einen Zusammenhang, den die Daten nicht hergeben.
        """
        return max((max(b.income_cents, b.expense_cents) for b in self.months), default=0)

    @property
    def avg_expense_cents(self) -> int:
        """Ausgabe pro angefangenem Tag der Periode, kaufmännisch gerundet."""
        days = max(self.period.elapsed_days, 1)
        return int((Decimal(self.expense_cents) / days).quantize(Decimal(1)))

    @property
    def expense_delta_cents(self) -> int | None:
        """Mehr- oder Minderausgabe gegenüber der Vorperiode.

        ``None``, wenn die Vorperiode leer war: „+100 %" gegenüber nichts ist
        keine Aussage, sondern nur der erste Monat mit Daten.
        """
        if self.prev_expense_cents == 0:
            return None
        return self.expense_cents - self.prev_expense_cents

    @property
    def prev_saldo_cents(self) -> int:
        return self.prev_income_cents - self.prev_expense_cents

    @property
    def saldo_delta_cents(self) -> int | None:
        """Veränderung des Periodensaldos — die Zeile unter der großen Zahl.

        Bewusst eine eigene Kennzahl und nicht ``expense_delta_cents``: die
        große Zahl ist der Saldo, und darunter etwas über die *Ausgaben* zu
        schreiben wäre eine Zeile, die auf eine andere Zahl zeigt als die, unter
        der sie steht.
        """
        if self.prev_income_cents == 0 and self.prev_expense_cents == 0:
            return None
        return self.saldo_cents - self.prev_saldo_cents


# --------------------------------------------------------------------------- #
# Perioden
# --------------------------------------------------------------------------- #


def _month_start(year: int, month: int, tz: ZoneInfo) -> datetime:
    """Monatsanfang in der Zone des Benutzers, als UTC-Zeitpunkt.

    In Europe/Berlin fällt die Sommerzeitumstellung immer auf den letzten
    Sonntag im März bzw. Oktober und damit nie auf einen Monatsersten — der
    naive Aufbau mit ``tzinfo=`` war dort eindeutig. Für eine beliebige Zone
    gilt das nicht mehr: Lord Howe Island und einige historische Zonen haben
    ihre Umstellung schon auf einem Monatsersten gehabt.

    ``fold=0`` ist deshalb ausdrücklich gesetzt und nicht dem Zufall
    überlassen: bei einer doppelt vorhandenen Stunde gilt die **erste**, der
    Monat fängt also so früh an wie möglich. Eine übersprungene Stunde
    (Vorwärtssprung um Mitternacht) rechnet ``astimezone`` ohnehin auf einen
    eindeutigen Zeitpunkt ab. Wichtig ist nur, dass Anfang und Ende einer
    Periode dieselbe Regel benutzen — sonst fehlt oder doppelt sich eine
    Stunde zwischen zwei Monaten, und die Summen gehen nicht mehr auf.
    """
    return datetime(year, month, 1, tzinfo=tz, fold=0).astimezone(timezone.utc)


def _add_month(year: int, month: int, delta: int) -> tuple[int, int]:
    index = (year * 12 + month - 1) + delta
    return index // 12, index % 12 + 1


def _elapsed_days(start_local: datetime, end_local: datetime, now_local: datetime) -> int:
    if now_local >= end_local:
        return (end_local.date() - start_local.date()).days
    if now_local < start_local:
        return 0
    return (now_local.date() - start_local.date()).days + 1


def resolve_period(
    kind: str | None,
    key: str | None,
    *,
    now: datetime | None = None,
    lang: str = i18n.DEFAULT_LANGUAGE,
    tz_name: str = REPORT_TZ_NAME,
) -> Period:
    """Baut die Periode aus den Query-Parametern der Seite.

    Unbrauchbare Eingaben fallen still auf „aktuell" zurück. Die Seite ist eine
    Anzeige; ein 422 für ein vertipptes ``?monat=`` hilft niemandem.
    """
    lang = i18n.normalize(lang)
    tz_name = timezones.normalize(tz_name)
    tz = ZoneInfo(tz_name)
    now_local = (now or datetime.now(timezone.utc)).astimezone(tz)
    kind = KIND_YEAR if kind == KIND_YEAR else KIND_MONTH

    year, month = now_local.year, now_local.month
    if key:
        try:
            if kind == KIND_MONTH:
                raw_year, raw_month = key.split("-", 1)
                year, month = int(raw_year), int(raw_month)
                if not 1 <= month <= 12:
                    raise ValueError(key)
            else:
                year, month = int(key), 1
            if not 1 <= year <= 9999:
                raise ValueError(key)
        except (ValueError, TypeError):
            year, month = now_local.year, now_local.month
            if kind == KIND_YEAR:
                month = 1

    if kind == KIND_MONTH:
        start = _month_start(year, month, tz)
        end = _month_start(*_add_month(year, month, 1), tz)
        prev_year, prev_month = _add_month(year, month, -1)
        next_year, next_month = _add_month(year, month, 1)
        this_key = f"{year:04d}-{month:02d}"
        prev_key = f"{prev_year:04d}-{prev_month:02d}"
        next_key = f"{next_year:04d}-{next_month:02d}"
        # Als Vorlage aus dem Katalog und nicht als f-String: das Spanische
        # setzt ein „de" dazwischen („agosto de 2026").
        label = i18n.t(
            "report.month_label", lang, month=i18n.month_name(month, lang), year=year
        )
    else:
        start, end = _month_start(year, 1, tz), _month_start(year + 1, 1, tz)
        this_key = f"{year:04d}"
        prev_key = f"{year - 1:04d}"
        next_key = f"{year + 1:04d}"
        label = i18n.t("report.year_label", lang, year=year)

    return Period(
        kind=kind,
        key=this_key,
        label=label,
        start=start,
        end=end,
        prev_key=prev_key,
        next_key=None if end.astimezone(tz) > now_local else next_key,
        elapsed_days=_elapsed_days(start.astimezone(tz), end.astimezone(tz), now_local),
        lang=lang,
        tz_name=tz_name,
    )


def _previous_period(period: Period) -> Period:
    return resolve_period(
        period.kind, period.prev_key, now=period.start, lang=period.lang, tz_name=period.tz_name
    )


def _elapsed_steps(period: Period) -> int:
    """Wie viele Stützpunkte die Saldokurve hat — angefangene Tage bzw. Monate.

    Die Kurve endet am heutigen Tag und nicht am Monatsende. Eine waagerechte
    Linie über die restlichen zwei Wochen sähe aus wie „da passiert nichts
    mehr", ist aber nur „das ist noch nicht passiert".

    Im Monatsmodus ist ein Schritt ein Tag, das ist genau ``elapsed_days``. Im
    Jahresmodus ein Monat — und weil eine Jahresperiode immer am 1. Januar
    beginnt, ist die Monatszahl des zuletzt angefangenen Tages zugleich die
    Anzahl der angefangenen Monate.
    """
    if period.elapsed_days <= 0:
        return 0
    if period.kind == KIND_MONTH:
        return period.elapsed_days
    start = period.start.astimezone(period.tz).date()
    return (start + timedelta(days=period.elapsed_days - 1)).month


# --------------------------------------------------------------------------- #
# Aggregate
# --------------------------------------------------------------------------- #


def _in_period(led, period: Period, currency: str) -> list:
    """Der gemeinsame Filter aller Aggregate.

    ``led`` ist die Ledger-Subquery des Benutzers — der Eigentümerfilter steckt
    dort und kann hier gar nicht mehr vergessen werden. Genau darum geht es:
    die Auswertung besteht aus elf Abfragen, und eine davon ohne
    Eigentümerfilter zeigte fremde Zahlen, ohne dass es irgendwo auffiele.
    """
    return [
        led.c.booked_at >= period.start,
        led.c.booked_at < period.end,
        led.c.currency == currency,
    ]


def _expenses_only(led, period: Period, currency: str) -> list:
    return [*_in_period(led, period, currency), led.c.amount_cents < 0]


async def _primary_currency(
    session: AsyncSession, user_id: uuid.UUID
) -> tuple[str, tuple[tuple[str, int], ...]]:
    """Leitwährung und Saldo aller übrigen Währungen.

    Die Leitwährung ist die mit den meisten Buchungen, nicht die größte Summe:
    eine einzelne Urlaubsrechnung in CHF soll die Seite nicht übernehmen.
    """
    led = ledger.transactions(user_id)
    rows = (
        await session.execute(
            select(
                led.c.currency,
                func.count().label("n"),
                func.sum(led.c.amount_cents),
            ).group_by(led.c.currency)
        )
    ).all()
    if not rows:
        return "EUR", ()

    ordered = sorted(rows, key=lambda r: (-int(r[1]), r[0]))
    primary = ordered[0][0]
    others = tuple((r[0], int(r[2] or 0)) for r in ordered[1:])
    return primary, others


async def _totals(
    session: AsyncSession, user_id: uuid.UUID, period: Period, currency: str
) -> tuple[int, int, int]:
    """Einnahmen, Ausgaben (positiv) und Anzahl Buchungen der Periode."""
    led = ledger.transactions(user_id)
    income = func.sum(func.greatest(led.c.amount_cents, 0))  # positive Beträge, sonst 0
    expense = func.sum(func.greatest(-led.c.amount_cents, 0))

    row = (
        await session.execute(
            select(income, expense, func.count()).where(*_in_period(led, period, currency))
        )
    ).one()
    return int(row[0] or 0), int(row[1] or 0), int(row[2] or 0)


async def _cumulative(
    session: AsyncSession, user_id: uuid.UUID, currency: str
) -> tuple[int, datetime | None]:
    led = ledger.transactions(user_id)
    row = (
        await session.execute(
            select(func.sum(led.c.amount_cents), func.min(led.c.booked_at)).where(
                led.c.currency == currency
            )
        )
    ).one()
    return int(row[0] or 0), row[1]


async def _category_expenses(
    session: AsyncSession, user_id: uuid.UUID, period: Period, currency: str
) -> list[tuple[str | None, int]]:
    led = ledger.transactions(user_id)
    rows = (
        await session.execute(
            select(led.c.category, func.sum(-led.c.amount_cents))
            .where(*_expenses_only(led, period, currency))
            .group_by(led.c.category)
        )
    ).all()
    # Nach Betrag absteigend, bei Gleichstand nach Namen — sonst tauscht die
    # Reihenfolge bei identischen Summen von Aufruf zu Aufruf und der Ring
    # färbt sich um, ohne dass sich etwas geändert hätte.
    return sorted(((c, int(v or 0)) for c, v in rows), key=lambda r: (-r[1], r[0] or ""))


async def _group_expenses(
    session: AsyncSession, user_id: uuid.UUID, period: Period, currency: str
) -> list[tuple[str | None, str | None, int]]:
    """Warengruppen je Buchungskategorie, aus den Positionen.

    Vorzeichen gedreht wie überall hier. Eine Warengruppe kann dabei negativ
    herauskommen — das ist eine Zeile, die Geld zurückgebracht hat, oder eine,
    von der mehr abgegeben als selbst getragen wurde.
    """
    led = ledger.transactions(user_id)
    its = ledger.items(user_id)
    rows = (
        await session.execute(
            select(
                led.c.category,
                its.c.group_category,
                func.sum(-its.c.amount_cents),
            )
            .select_from(its)
            .join(led, led.c.transaction_id == its.c.transaction_id)
            .where(*_expenses_only(led, period, currency))
            .group_by(led.c.category, its.c.group_category)
        )
    ).all()
    return [(t, g, int(v or 0)) for t, g, v in rows]


async def _expenses_without_items(
    session: AsyncSession, user_id: uuid.UUID, period: Period, currency: str
) -> dict[str | None, int]:
    """Ausgaben aus Buchungen, an denen gar keine Positionen hängen.

    Ohne diesen Eimer fehlte im Detailfenster genau der Teil, den die
    Aufschlüsselung nicht erklären kann — und die Summe darin ginge nicht auf.

    Gefragt wird nach Elementen **im Ledger**, nicht an der Buchung: ein
    übernommener Anteil bringt nur die Elemente mit, die tatsächlich geteilt
    wurden. Hinge die Frage an ``line_items``, fiele ein Anteil ohne
    Elementzeilen durch beide Raster.
    """
    led = ledger.transactions(user_id)
    its = ledger.items(user_id)
    has_items = (
        select(its.c.transaction_id)
        .where(its.c.transaction_id == led.c.transaction_id)
        .exists()
    )
    rows = (
        await session.execute(
            select(led.c.category, func.sum(-led.c.amount_cents))
            .where(*_expenses_only(led, period, currency), ~has_items)
            .group_by(led.c.category)
        )
    ).all()
    return {c: int(v or 0) for c, v in rows}


async def _month_bars(
    session: AsyncSession, user_id: uuid.UUID, period: Period, currency: str
) -> tuple[MonthBar, ...]:
    """Zwölf Monate, endend mit dem letzten Monat der Periode.

    Im Monatsmodus ist das der gewählte Monat selbst — er soll im Verlauf
    sichtbar sein, sonst zeigt die Grafik alles außer dem, was man ansieht. Im
    Jahresmodus fällt derselbe Ausdruck genau auf die zwölf Monate des Jahres.

    Gruppiert über die *lokale* Monatsgrenze, nicht über UTC — sonst rutschen
    die Buchungen der ersten Nachtstunden in den Vormonat.
    """
    end_local = period.end.astimezone(period.tz)
    last_year, last_month = _add_month(end_local.year, end_local.month, -1)

    first_year, first_month = _add_month(last_year, last_month, -(MONTH_COUNT - 1))
    window_start = _month_start(first_year, first_month, period.tz)
    window_end = _month_start(*_add_month(last_year, last_month, 1), period.tz)

    led = ledger.transactions(user_id)
    local_ts = func.timezone(period.tz_name, led.c.booked_at)
    bucket = func.date_trunc("month", local_ts).label("bucket")

    rows = (
        await session.execute(
            select(
                bucket,
                func.sum(func.greatest(led.c.amount_cents, 0)),
                func.sum(func.greatest(-led.c.amount_cents, 0)),
            )
            .where(
                led.c.booked_at >= window_start,
                led.c.booked_at < window_end,
                led.c.currency == currency,
            )
            .group_by(bucket)
        )
    ).all()
    # date_trunc auf einem lokalen Zeitstempel liefert naiv zurück — Jahr und
    # Monat daraus zu lesen ist genau das, was hier gebraucht wird.
    found = {(r[0].year, r[0].month): (int(r[1] or 0), int(r[2] or 0)) for r in rows}

    bars: list[MonthBar] = []
    for offset in range(MONTH_COUNT):
        y, m = _add_month(first_year, first_month, offset)
        income, expense = found.get((y, m), (0, 0))
        bars.append(
            MonthBar(
                key=f"{y:04d}-{m:02d}",
                label=i18n.month_name(m, period.lang, abbr=True),
                income_cents=income,
                expense_cents=expense,
            )
        )
    return tuple(bars)


async def _saldo_curve(
    session: AsyncSession, user_id: uuid.UUID, period: Period, currency: str
) -> SaldoCurve:
    """Der kumulierte Saldo über die Periode, als fertige SVG-Geometrie.

    Zwei Abfragen: der Stand **vor** der Periode und die Veränderungen darin,
    gebucketet über die lokale Tages- bzw. Monatsgrenze. Aufaddiert wird in
    Python — eine Fensterfunktion in SQL wäre hier nur eine Fensterfunktion in
    SQL, denn die Lücken (Tage ohne Buchung) müssten trotzdem in Python
    aufgefüllt werden.

    Die Kurve ist eine *kumulierte* Größe. Der letzte Punkt einer laufenden
    Periode ist deshalb genau ``cumulative_cents`` — die große Zahl im Ring.
    """
    led = ledger.transactions(user_id)
    opening = int(
        (
            await session.execute(
                select(func.sum(led.c.amount_cents)).where(
                    led.c.currency == currency,
                    led.c.booked_at < period.start,
                )
            )
        ).scalar()
        or 0
    )

    by_month = period.kind == KIND_YEAR
    local_ts = func.timezone(period.tz_name, led.c.booked_at)
    bucket = func.date_trunc("month" if by_month else "day", local_ts).label("bucket")
    rows = (
        await session.execute(
            select(bucket, func.sum(led.c.amount_cents))
            .where(*_in_period(led, period, currency))
            .group_by(bucket)
        )
    ).all()
    # date_trunc auf einem lokalen Zeitstempel liefert naiv zurück; Jahr, Monat
    # und Tag daraus sind genau der Schlüssel, der hier gebraucht wird. Bei
    # „month" ist der Tag immer 1, der Schlüssel bleibt damit einheitlich.
    found = {(r[0].year, r[0].month, r[0].day): int(r[1] or 0) for r in rows}

    lang = period.lang
    start_local = period.start.astimezone(period.tz)
    raw: list[tuple[str, str, int, int]] = [
        (i18n.t("report.before_short", lang), i18n.t("report.before_long", lang), opening, 0)
    ]

    running = opening
    for step in range(_elapsed_steps(period)):
        if by_month:
            year, month = _add_month(start_local.year, start_local.month, step)
            key = (year, month, 1)
            label = i18n.month_name(month, lang, abbr=True)
            long_label = i18n.t(
                "report.month_label", lang, month=i18n.month_name(month, lang), year=year
            )
        else:
            day = start_local.date() + timedelta(days=step)
            key = (day.year, day.month, day.day)
            # Der Punkt hinter der Tageszahl ist deutsche Ordnungszahl-
            # Schreibweise („7."). Im Englischen und Spanischen steht dort nur
            # die Ziffer, sonst liest sich die Marke wie ein Satzende.
            label = f"{day.day}." if lang == "de" else str(day.day)
            long_label = i18n.format_date(day, lang)
        delta = found.get(key, 0)
        running += delta
        raw.append((label, long_label, running, delta))

    # ``next_key is None`` heißt: die Periode läuft noch, der letzte Punkt ist
    # also wirklich heute. Auf einem abgeschlossenen Monat wäre „Heute" falsch.
    running_period = period.next_key is None
    end_label = i18n.t("report.today", lang) if running_period else raw[-1][0]
    return _curve_geometry(raw, end_label)


def _curve_ticks(points: tuple[CurvePoint, ...]) -> tuple[CurveTick, ...]:
    """Höchstens ``CURVE_MAX_TICKS`` Datumsmarken, gleichmäßig verteilt.

    Der Stand *davor* bekommt keine Marke: er ist kein Tag der Periode, und
    unter der Achse hätte er nichts zu suchen.
    """
    body = points[1:]
    if not body:
        return ()

    count = min(CURVE_MAX_TICKS, len(body))
    if count == 1:
        return (CurveTick(label=body[0].label, x=body[0].x),)

    picked: list[int] = []
    for step in range(count):
        index = round(step * (len(body) - 1) / (count - 1))
        if index not in picked:
            picked.append(index)
    return tuple(CurveTick(label=body[i].label, x=body[i].x) for i in picked)


def _curve_geometry(
    raw: list[tuple[str, str, int, int]], end_label: str
) -> SaldoCurve:
    """Rechnet die Stützpunkte in Bildkoordinaten um.

    Getrennt vom Aggregat, weil hier nichts mehr an der Datenbank hängt und
    genau diese Rechnung die Fälle hat, die man einzeln prüfen will: ein
    einzelner Punkt, eine waagerechte Kurve, ein Verlauf durch die Null.
    """
    if len(raw) < 2:
        return SaldoCurve(
            points=(), ticks=(), min_cents=0, max_cents=0,
            zero_y=None, line="", area="", end_label=end_label,
        )  # fmt: skip

    values = [saldo for _, _, saldo, _ in raw]
    lo, hi = min(values), max(values)
    plot = CURVE_HEIGHT - CURVE_PAD_TOP - CURVE_PAD_BOTTOM

    def to_y(cents: int) -> float:
        # Waagerechte Kurve: ohne Spannweite gibt es kein „oben" und „unten",
        # und ein Wert geteilt durch null wäre ohnehin keine Antwort.
        if hi == lo:
            return round(CURVE_PAD_TOP + plot / 2, 2)
        return round(CURVE_PAD_TOP + (hi - cents) / (hi - lo) * plot, 2)

    span = CURVE_WIDTH - 2 * CURVE_INSET_X
    step_x = span / (len(raw) - 1)
    points = tuple(
        CurvePoint(
            label=label,
            long_label=long_label,
            saldo_cents=saldo,
            delta_cents=delta,
            x=round(CURVE_INSET_X + index * step_x, 2),
            y=to_y(saldo),
        )
        for index, (label, long_label, saldo, delta) in enumerate(raw)
    )

    # Waagerechter Auslauf bis an beide Blockränder. Ohne ihn klebte der
    # Endpunkt-Kreis halb außerhalb der Fläche, und die Kurve sähe an der Kante
    # abgeschnitten aus statt angeschnitten.
    first, last = points[0], points[-1]
    line = " ".join(
        [f"0,{first.y}", *(f"{p.x},{p.y}" for p in points), f"{CURVE_WIDTH:g},{last.y}"]
    )
    area = (
        f"M 0,{CURVE_HEIGHT:g} L 0,{first.y} "
        + " ".join(f"L {p.x},{p.y}" for p in points)
        + f" L {CURVE_WIDTH:g},{last.y} L {CURVE_WIDTH:g},{CURVE_HEIGHT:g} Z"
    )

    return SaldoCurve(
        points=points,
        ticks=_curve_ticks(points),
        min_cents=lo,
        max_cents=hi,
        zero_y=to_y(0) if lo <= 0 <= hi else None,
        line=line,
        area=area,
        end_label=end_label,
    )


async def _top_merchants(
    session: AsyncSession, user_id: uuid.UUID, period: Period, currency: str
) -> tuple[Rank, ...]:
    led = ledger.transactions(user_id)
    rows = (
        await session.execute(
            select(
                led.c.merchant,
                func.sum(-led.c.amount_cents).label("cents"),
                func.count(),
            )
            .where(*_expenses_only(led, period, currency))
            .group_by(led.c.merchant)
            .order_by(func.sum(-led.c.amount_cents).desc(), led.c.merchant)
            .limit(TOP_LIST_LIMIT)
        )
    ).all()
    no_merchant = i18n.t("report.no_merchant", period.lang)
    return tuple(
        Rank(label=m or no_merchant, cents=int(v or 0), count=int(n)) for m, v, n in rows
    )


# --------------------------------------------------------------------------- #
# Ring
# --------------------------------------------------------------------------- #


def _shares(values: list[int], total: int) -> list[Decimal]:
    """Prozentanteile mit einer Nachkommastelle, die sich auf 100,0 summieren.

    Der letzte Anteil bekommt die Rundungsdifferenz. Ohne das steht unter einer
    Legende irgendwann „99,7 %", und ab da glaubt niemand mehr der Tabelle.
    """
    if total <= 0 or not values:
        return [Decimal("0.0") for _ in values]

    quant = Decimal("0.1")
    shares = [
        (Decimal(v) * _HUNDRED / Decimal(total)).quantize(quant) for v in values
    ]
    shares[-1] = _HUNDRED - sum(shares[:-1])
    return shares


def _build_slices(
    categories: list[tuple[str | None, int]],
    groups: list[tuple[str | None, str | None, int]],
    without_items: dict[str | None, int],
    total: int,
    lang: str,
) -> tuple[Slice, ...]:
    """Top-Kategorien plus „Sonstiges", jeweils mit Warengruppen-Aufschlüsselung.

    Die Kategorienamen selbst werden **nicht** übersetzt: sie stehen als
    Freitext in ``transactions.category``, ein Mensch hat sie dort eingetippt,
    und in einer anderen Sprache wären sie nicht dieselbe Kategorie. Übersetzt
    werden nur die Eimer, die diese Schicht selbst erfindet.
    """
    if total <= 0 or not categories:
        return ()

    head = categories[:RING_SLOTS]
    tail = categories[RING_SLOTS:]

    no_category = i18n.t("report.no_category", lang)

    # (Beschriftung, welche DB-Kategorien dazugehören, Betrag, ist_sammelposten)
    members: list[tuple[str, list[str | None], int, bool]] = [
        (name or no_category, [name], cents, False) for name, cents in head
    ]
    if tail:
        members.append(
            (
                i18n.t("report.other_bucket", lang),
                [name for name, _ in tail],
                sum(c for _, c in tail),
                True,
            )
        )

    shares = _shares([cents for _, _, cents, _ in members], total)

    slices: list[Slice] = []
    offset = 0.0
    for index, ((label, keys, cents, is_rest), share) in enumerate(
        zip(members, shares, strict=True)
    ):
        fraction = float(share) / 100.0
        # Die Lücke wird vom Segment abgezogen, nicht zwischen die Segmente
        # gerechnet: so bleibt der Ring geschlossen und die Winkel stimmen.
        dash = max(RING_MIN_DASH, fraction * RING_CIRCUMFERENCE - RING_GAP)
        slices.append(
            Slice(
                key=f"cat-{index}",
                label=label,
                cents=cents,
                share=share,
                # Am Sammelposten hängt die neutrale Farbe, an allem anderen
                # eine Stufe der Rampe. Die Fallunterscheidung läuft über das
                # Kennzeichen, nicht über die Beschriftung — eine echte
                # Kategorie darf „Sonstiges" heißen.
                color=f"var(--ring-{'rest' if is_rest else index + 1})",
                dash=round(dash, 2),
                offset=round(-offset, 2),
                groups=_groups_for(keys, groups, without_items, cents, lang),
            )
        )
        offset += fraction * RING_CIRCUMFERENCE

    return tuple(slices)


def _groups_for(
    keys: list[str | None],
    groups: list[tuple[str | None, str | None, int]],
    without_items: dict[str | None, int],
    total: int,
    lang: str,
) -> tuple[Rank, ...]:
    """Warengruppen eines Segments, inklusive der beiden Rest-Eimer.

    Die Aufschlüsselung geht immer auf die Segmentsumme auf. Das ist kein
    Schönheitsdienst: eine Liste, die weniger zeigt als der Ring behauptet,
    lässt genau die Lücke offen, die man auf einer Auswertungsseite sucht.
    """
    wanted = set(keys)
    buckets: dict[str, int] = {}

    no_group = i18n.t("report.no_group", lang)
    for tx_category, group, cents in groups:
        if tx_category not in wanted:
            continue
        label = group or no_group
        buckets[label] = buckets.get(label, 0) + cents

    no_items = sum(without_items.get(key, 0) for key in keys)
    if no_items:
        label = i18n.t("report.no_items", lang)
        buckets[label] = buckets.get(label, 0) + no_items

    rest = total - sum(buckets.values())
    if rest:
        # Positionen ohne Betrag, mehr nicht — aber sichtbar statt verschluckt.
        label = i18n.t("report.unassigned", lang)
        buckets[label] = buckets.get(label, 0) + rest

    # Nullzeilen fliegen raus: eine Position ohne Betrag erzeugt sonst eine
    # Warengruppe mit 0,00 €, die nichts behauptet und nur die Liste verlängert.
    # Ihr Anteil steckt dann im Restposten, wo er sichtbar bleibt.
    return tuple(
        Rank(label=label, cents=cents)
        for label, cents in sorted(buckets.items(), key=lambda kv: (-kv[1], kv[0]))
        if cents
    )


def _top_groups(groups: list[tuple[str | None, str | None, int]]) -> tuple[Rank, ...]:
    buckets: dict[str, int] = {}
    for _, group, cents in groups:
        if group is None:
            continue  # „ohne Warengruppe" ist keine Warengruppe
        buckets[group] = buckets.get(group, 0) + cents

    ranked = sorted(buckets.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_LIST_LIMIT]
    return tuple(Rank(label=label, cents=cents) for label, cents in ranked)


# --------------------------------------------------------------------------- #
# Einstieg
# --------------------------------------------------------------------------- #


async def build_report(
    session: AsyncSession,
    user_id: uuid.UUID,
    kind: str | None = None,
    key: str | None = None,
    now: datetime | None = None,
    lang: str = i18n.DEFAULT_LANGUAGE,
    tz_name: str = REPORT_TZ_NAME,
) -> Report:
    """Alles, was die Startseite ``/`` anzeigt — elf Aggregate, keine Schleife über Buchungen.

    ``now`` gibt es nur für Tests: „bis heute" steckt in ``elapsed_days`` und in
    der Länge der Saldokurve, und beides wäre sonst nur an einem echten
    Kalendertag prüfbar. Im Betrieb bleibt der Parameter leer.

    ``lang`` beschriftet: Monatsnamen, Periodenlabel und die Eimer, die diese
    Schicht selbst erfindet („Sonstiges", „ohne Warengruppe"). Kategorien und
    Warengruppen kommen aus der Datenbank und bleiben unangetastet.
    """
    period = resolve_period(kind, key, now=now, lang=lang, tz_name=tz_name)
    currency, others = await _primary_currency(session, user_id)

    income, expense, count = await _totals(session, user_id, period, currency)
    cumulative, first_booked_at = await _cumulative(session, user_id, currency)
    prev_income, prev_expense, _ = await _totals(
        session, user_id, _previous_period(period), currency
    )

    categories = await _category_expenses(session, user_id, period, currency)
    groups = await _group_expenses(session, user_id, period, currency)
    without_items = await _expenses_without_items(session, user_id, period, currency)

    return Report(
        period=period,
        currency=currency,
        other_currencies=others,
        income_cents=income,
        expense_cents=expense,
        saldo_cents=income - expense,
        transaction_count=count,
        cumulative_cents=cumulative,
        first_booked_at=first_booked_at,
        prev_expense_cents=prev_expense,
        prev_income_cents=prev_income,
        categories=_build_slices(categories, groups, without_items, expense, period.lang),
        months=await _month_bars(session, user_id, period, currency),
        merchants=await _top_merchants(session, user_id, period, currency),
        groups=_top_groups(groups),
        saldo_curve=await _saldo_curve(session, user_id, period, currency),
    )


__all__ = [
    "KIND_MONTH",
    "KIND_YEAR",
    "CurvePoint",
    "CurveTick",
    "MonthBar",
    "Period",
    "Rank",
    "Report",
    "SaldoCurve",
    "Slice",
    "build_report",
    "resolve_period",
]
