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
vom 1. März 00:30 Berliner Zeit gehört in den März und nicht in den Februar.
Deshalb ``REPORT_TZ``: die Periodengrenzen werden in Berliner Zeit gebildet und
erst dann nach UTC gedreht, und die Monatsbalken gruppieren über
``booked_at AT TIME ZONE 'Europe/Berlin'``.

**Es wird nur eine Währung ausgewertet.** ``amount_cents`` über verschiedene
``currency``-Werte zu summieren ergäbe eine Zahl, die nichts bedeutet. Die
Leitwährung ist die mit den meisten Buchungen; alles andere steht als Hinweis
daneben statt still mitaddiert zu werden.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from math import pi
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.line_item import LineItem
from app.models.transaction import Transaction

# Eine Konstante, kein verstreuter String: die Zeitzone entscheidet, in welchen
# Monat eine Buchung fällt, und zwei Fassungen davon wären zwei Wahrheiten.
REPORT_TZ_NAME = "Europe/Berlin"
REPORT_TZ = ZoneInfo(REPORT_TZ_NAME)

KIND_MONTH = "month"
KIND_YEAR = "year"

# Farbige Ringsegmente. Der Rest wird zu „Sonstiges" gebündelt — ein Ring mit
# zwanzig Segmenten ist Konfetti, und ab etwa sieben Farbklassen verschwimmen
# benachbarte ohnehin.
RING_SLOTS = 5
TOP_LIST_LIMIT = 5
MONTH_COUNT = 12

MONTH_NAMES = (
    "Januar", "Februar", "März", "April", "Mai", "Juni",
    "Juli", "August", "September", "Oktober", "November", "Dezember",
)  # fmt: skip
MONTH_ABBR = (
    "Jan", "Feb", "Mär", "Apr", "Mai", "Jun",
    "Jul", "Aug", "Sep", "Okt", "Nov", "Dez",
)  # fmt: skip

LABEL_NO_CATEGORY = "ohne Kategorie"
LABEL_NO_GROUP = "ohne Warengruppe"
LABEL_NO_ITEMS = "ohne Elemente"
LABEL_UNASSIGNED = "nicht zugeordnet"
LABEL_OTHER = "Sonstiges"
LABEL_NO_MERCHANT = "ohne Händler"

# Ringgeometrie. Kein Anzeigeformat, sondern Rechnerei — deshalb hier und nicht
# im Template: Jinja kann das, aber nicht lesbar.
RING_RADIUS = 60.0
RING_CIRCUMFERENCE = 2 * pi * RING_RADIUS
# 2 px Lücke in Hintergrundfarbe zwischen den Flächen. Trennt die Segmente, ohne
# ihnen einen Rahmen zu geben — ein Rahmen um jede Fläche macht den Ring laut.
RING_GAP = 2.0
RING_MIN_DASH = 1.0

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
    categories: tuple[Slice, ...]
    months: tuple[MonthBar, ...]
    merchants: tuple[Rank, ...]
    groups: tuple[Rank, ...]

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


# --------------------------------------------------------------------------- #
# Perioden
# --------------------------------------------------------------------------- #


def _month_start(year: int, month: int) -> datetime:
    """Monatsanfang in Berliner Zeit, als UTC-Zeitpunkt.

    Die Sommerzeitumstellung fällt in Europe/Berlin immer auf den letzten
    Sonntag im März bzw. Oktober und damit nie auf einen Monatsersten — der
    naive Aufbau mit ``tzinfo=`` ist hier deshalb eindeutig.
    """
    return datetime(year, month, 1, tzinfo=REPORT_TZ).astimezone(timezone.utc)


def _add_month(year: int, month: int, delta: int) -> tuple[int, int]:
    index = (year * 12 + month - 1) + delta
    return index // 12, index % 12 + 1


def _elapsed_days(start_local: datetime, end_local: datetime, now_local: datetime) -> int:
    if now_local >= end_local:
        return (end_local.date() - start_local.date()).days
    if now_local < start_local:
        return 0
    return (now_local.date() - start_local.date()).days + 1


def resolve_period(kind: str | None, key: str | None, *, now: datetime | None = None) -> Period:
    """Baut die Periode aus den Query-Parametern der Seite.

    Unbrauchbare Eingaben fallen still auf „aktuell" zurück. Die Seite ist eine
    Anzeige; ein 422 für ein vertipptes ``?monat=`` hilft niemandem.
    """
    now_local = (now or datetime.now(timezone.utc)).astimezone(REPORT_TZ)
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
        start, end = _month_start(year, month), _month_start(*_add_month(year, month, 1))
        prev_year, prev_month = _add_month(year, month, -1)
        next_year, next_month = _add_month(year, month, 1)
        this_key = f"{year:04d}-{month:02d}"
        prev_key = f"{prev_year:04d}-{prev_month:02d}"
        next_key = f"{next_year:04d}-{next_month:02d}"
        label = f"{MONTH_NAMES[month - 1]} {year}"
    else:
        start, end = _month_start(year, 1), _month_start(year + 1, 1)
        this_key = f"{year:04d}"
        prev_key = f"{year - 1:04d}"
        next_key = f"{year + 1:04d}"
        label = f"Jahr {year}"

    return Period(
        kind=kind,
        key=this_key,
        label=label,
        start=start,
        end=end,
        prev_key=prev_key,
        next_key=None if end.astimezone(REPORT_TZ) > now_local else next_key,
        elapsed_days=_elapsed_days(start.astimezone(REPORT_TZ), end.astimezone(REPORT_TZ), now_local),
    )


def _previous_period(period: Period) -> Period:
    return resolve_period(period.kind, period.prev_key, now=period.start)


# --------------------------------------------------------------------------- #
# Aggregate
# --------------------------------------------------------------------------- #


def _in_period(user_id: uuid.UUID, period: Period, currency: str) -> list:
    """Der gemeinsame Filter aller Aggregate — Eigentümer zuerst.

    Dass ``user_id`` hier steht und nicht in jedem einzelnen SELECT, ist der
    ganze Punkt dieser Funktion: die Auswertung besteht aus acht Abfragen, und
    eine davon ohne Eigentümerfilter zeigte fremde Zahlen, ohne dass es
    irgendwo auffiele. Die zwei Aggregate, die *nicht* über eine Periode
    laufen (``_primary_currency``, ``_cumulative``), tragen ihn deshalb
    ausdrücklich selbst.
    """
    return [
        Transaction.user_id == user_id,
        Transaction.booked_at >= period.start,
        Transaction.booked_at < period.end,
        Transaction.currency == currency,
    ]


def _expenses_only(user_id: uuid.UUID, period: Period, currency: str) -> list:
    return [*_in_period(user_id, period, currency), Transaction.amount_cents < 0]


async def _primary_currency(
    session: AsyncSession, user_id: uuid.UUID
) -> tuple[str, tuple[tuple[str, int], ...]]:
    """Leitwährung und Saldo aller übrigen Währungen.

    Die Leitwährung ist die mit den meisten Buchungen, nicht die größte Summe:
    eine einzelne Urlaubsrechnung in CHF soll die Seite nicht übernehmen.
    """
    rows = (
        await session.execute(
            select(
                Transaction.currency,
                func.count().label("n"),
                func.sum(Transaction.amount_cents),
            )
            .where(Transaction.user_id == user_id)
            .group_by(Transaction.currency)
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
    income = func.sum(
        func.greatest(Transaction.amount_cents, 0)
    )  # positive Beträge, sonst 0
    expense = func.sum(func.greatest(-Transaction.amount_cents, 0))

    row = (
        await session.execute(
            select(income, expense, func.count()).where(*_in_period(user_id, period, currency))
        )
    ).one()
    return int(row[0] or 0), int(row[1] or 0), int(row[2] or 0)


async def _cumulative(
    session: AsyncSession, user_id: uuid.UUID, currency: str
) -> tuple[int, datetime | None]:
    row = (
        await session.execute(
            select(func.sum(Transaction.amount_cents), func.min(Transaction.booked_at)).where(
                Transaction.user_id == user_id, Transaction.currency == currency
            )
        )
    ).one()
    return int(row[0] or 0), row[1]


async def _category_expenses(
    session: AsyncSession, user_id: uuid.UUID, period: Period, currency: str
) -> list[tuple[str | None, int]]:
    rows = (
        await session.execute(
            select(Transaction.category, func.sum(-Transaction.amount_cents))
            .where(*_expenses_only(user_id, period, currency))
            .group_by(Transaction.category)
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
    herauskommen — das ist eine Zeile, die Geld zurückgebracht hat.
    """
    rows = (
        await session.execute(
            select(
                Transaction.category,
                LineItem.category,
                func.sum(-LineItem.total_cents),
            )
            .join(LineItem, LineItem.transaction_id == Transaction.id)
            .where(*_expenses_only(user_id, period, currency))
            .group_by(Transaction.category, LineItem.category)
        )
    ).all()
    return [(t, g, int(v or 0)) for t, g, v in rows]


async def _expenses_without_items(
    session: AsyncSession, user_id: uuid.UUID, period: Period, currency: str
) -> dict[str | None, int]:
    """Ausgaben aus Buchungen, an denen gar keine Positionen hängen.

    Ohne diesen Eimer fehlte im Detailfenster genau der Teil, den die
    Aufschlüsselung nicht erklären kann — und die Summe darin ginge nicht auf.
    """
    has_items = (
        select(LineItem.id).where(LineItem.transaction_id == Transaction.id).exists()
    )
    rows = (
        await session.execute(
            select(Transaction.category, func.sum(-Transaction.amount_cents))
            .where(*_expenses_only(user_id, period, currency), ~has_items)
            .group_by(Transaction.category)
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
    end_local = period.end.astimezone(REPORT_TZ)
    last_year, last_month = _add_month(end_local.year, end_local.month, -1)

    first_year, first_month = _add_month(last_year, last_month, -(MONTH_COUNT - 1))
    window_start = _month_start(first_year, first_month)
    window_end = _month_start(*_add_month(last_year, last_month, 1))

    local_ts = func.timezone(REPORT_TZ_NAME, Transaction.booked_at)
    bucket = func.date_trunc("month", local_ts).label("bucket")

    rows = (
        await session.execute(
            select(
                bucket,
                func.sum(func.greatest(Transaction.amount_cents, 0)),
                func.sum(func.greatest(-Transaction.amount_cents, 0)),
            )
            .where(
                Transaction.user_id == user_id,
                Transaction.booked_at >= window_start,
                Transaction.booked_at < window_end,
                Transaction.currency == currency,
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
                label=MONTH_ABBR[m - 1],
                income_cents=income,
                expense_cents=expense,
            )
        )
    return tuple(bars)


async def _top_merchants(
    session: AsyncSession, user_id: uuid.UUID, period: Period, currency: str
) -> tuple[Rank, ...]:
    rows = (
        await session.execute(
            select(
                Transaction.merchant,
                func.sum(-Transaction.amount_cents).label("cents"),
                func.count(),
            )
            .where(*_expenses_only(user_id, period, currency))
            .group_by(Transaction.merchant)
            .order_by(func.sum(-Transaction.amount_cents).desc(), Transaction.merchant)
            .limit(TOP_LIST_LIMIT)
        )
    ).all()
    return tuple(
        Rank(label=m or LABEL_NO_MERCHANT, cents=int(v or 0), count=int(n))
        for m, v, n in rows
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
) -> tuple[Slice, ...]:
    """Top-Kategorien plus „Sonstiges", jeweils mit Warengruppen-Aufschlüsselung."""
    if total <= 0 or not categories:
        return ()

    head = categories[:RING_SLOTS]
    tail = categories[RING_SLOTS:]

    # (Beschriftung, welche DB-Kategorien dazugehören, Betrag, ist_sammelposten)
    members: list[tuple[str, list[str | None], int, bool]] = [
        (name or LABEL_NO_CATEGORY, [name], cents, False) for name, cents in head
    ]
    if tail:
        members.append((LABEL_OTHER, [name for name, _ in tail], sum(c for _, c in tail), True))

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
                groups=_groups_for(keys, groups, without_items, cents),
            )
        )
        offset += fraction * RING_CIRCUMFERENCE

    return tuple(slices)


def _groups_for(
    keys: list[str | None],
    groups: list[tuple[str | None, str | None, int]],
    without_items: dict[str | None, int],
    total: int,
) -> tuple[Rank, ...]:
    """Warengruppen eines Segments, inklusive der beiden Rest-Eimer.

    Die Aufschlüsselung geht immer auf die Segmentsumme auf. Das ist kein
    Schönheitsdienst: eine Liste, die weniger zeigt als der Ring behauptet,
    lässt genau die Lücke offen, die man auf einer Auswertungsseite sucht.
    """
    wanted = set(keys)
    buckets: dict[str, int] = {}

    for tx_category, group, cents in groups:
        if tx_category not in wanted:
            continue
        label = group or LABEL_NO_GROUP
        buckets[label] = buckets.get(label, 0) + cents

    no_items = sum(without_items.get(key, 0) for key in keys)
    if no_items:
        buckets[LABEL_NO_ITEMS] = buckets.get(LABEL_NO_ITEMS, 0) + no_items

    rest = total - sum(buckets.values())
    if rest:
        # Positionen ohne Betrag, mehr nicht — aber sichtbar statt verschluckt.
        buckets[LABEL_UNASSIGNED] = buckets.get(LABEL_UNASSIGNED, 0) + rest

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
) -> Report:
    """Alles, was die Startseite ``/`` anzeigt — acht Aggregate, keine Schleife über Buchungen."""
    period = resolve_period(kind, key)
    currency, others = await _primary_currency(session, user_id)

    income, expense, count = await _totals(session, user_id, period, currency)
    cumulative, first_booked_at = await _cumulative(session, user_id, currency)
    _, prev_expense, _ = await _totals(session, user_id, _previous_period(period), currency)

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
        categories=_build_slices(categories, groups, without_items, expense),
        months=await _month_bars(session, user_id, period, currency),
        merchants=await _top_merchants(session, user_id, period, currency),
        groups=_top_groups(groups),
    )


__all__ = [
    "KIND_MONTH",
    "KIND_YEAR",
    "MonthBar",
    "Period",
    "Rank",
    "Report",
    "Slice",
    "build_report",
    "resolve_period",
]
