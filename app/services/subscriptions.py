"""Abos: aus einer Regel werden Fälligkeiten, aus Fälligkeiten Buchungen.

Dieses Modul zerfällt in zwei Hälften, und die Trennung ist Absicht:

* **Oben steht reine Rechnerei** — aus Rhythmus, Startdatum und Zeitraum wird
  eine Liste von Kalendertagen. Kein Datenbankzugriff, keine Uhr, kein
  Benutzer. Das ist der Teil, in dem die Fehler sitzen (Monatsende,
  Schaltjahr, Quartalsversatz), und deshalb der Teil, den die Tests wirklich
  festnageln.
* **Unten steht der Nachhol-Lauf**, der diese Liste gegen das hält, was schon
  gebucht ist, und die Lücke schließt.

**Fälligkeiten werden nirgends gespeichert.** Es gibt kein ``next_due``, das
fortgeschrieben werden müsste. Was offen ist, ist die Differenz zwischen
``due_dates()`` und den vorhandenen ``external_id``-Werten — dieselbe
Entscheidung wie beim Zeilenparser (CLAUDE.md: „Nichts wird gespeichert, jeder
Aufruf rechnet neu"). Ein gespeicherter Zeiger müsste nach jedem Ausfall, jeder
Korrektur und jedem rückwirkenden Enddatum nachgezogen werden, und genau das
vergisst man.

**Monate werden auf dem Kalender gerechnet, nicht auf dem Vormonat.** Ein Abo
am 31. ist im Februar am 28. fällig und im März wieder am **31.** — würde man
den Monatsschritt auf das jeweils geklemmte Vordatum addieren, wanderte es nach
einem kurzen Monat dauerhaft nach vorn (31. → 28. → 28. → 28.). Deshalb rechnet
``_add_months`` auf dem Monatsindex und klemmt erst danach.

**Geklemmt wird nach unten, nie nach oben.** Der 31. im Februar wird zum 28.,
nicht zum 3. März. Ein in den Folgemonat gerutschter Termin läge in der
falschen Spalte der Monatsbalken, und die Auswertung ist der Ort, an dem das
auffällt — Monate später.
"""

from __future__ import annotations

import calendar
import hashlib
import logging
import uuid
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import i18n
from app.models.share import MODES, ExpenseShare
from app.models.subscription import UNIT_MONTH, UNIT_WEEK, UNIT_YEAR, Subscription
from app.models.transaction import SOURCE_SUBSCRIPTION, STATUS_CONFIRMED, Transaction
from app.money import round_half_up

# Die Zeitzone, in der dieser Haushalt „der 15." denkt. Kommt bewusst aus der
# Auswertung und wird nicht danebengestellt: eine zweite Festlegung derselben
# Zone wäre der Driftfall, bei dem eine Abo-Buchung am Monatsersten in der
# einen Ansicht im März und in der anderen im Februar landet.
from app.services import timezones
from app.services.reporting import REPORT_TZ_NAME
from app.services.shares import amount_for_mode

log = logging.getLogger(__name__)

# Notbremse gegen ein vertipptes Startdatum. 400 monatliche Fälligkeiten sind
# 33 Jahre, 400 wöchentliche knapp acht — beides erreicht kein echtes Abo,
# ``starts_on = 1970`` mit Wochenrhythmus dagegen sofort (rund 2.900).
#
# Bewusst **abbrechen statt kürzen**: wer die neuesten 400 bucht, lässt eine
# Lücke, die kein späterer Lauf mehr schließt; wer die ältesten 400 bucht,
# lässt das Abo bei jedem Seitenaufruf ein Stück weiter durch seine eigene
# Vergangenheit kriechen und zeigt zwischendurch Zwischenstände, die niemand
# einordnen kann. Der Regelfall ist ohnehin abgefangen, bevor es hierher
# kommt: das Anlegen zeigt die Zahl an (``preview_dates``).
MAX_BOOKINGS_PER_RUN = 400

__all__ = [
    "due_dates",
    "next_due",
    "next_due_for",
    "open_counts",
    "booked_at_for",
    "external_id_for",
    "external_id_prefix",
    "parse_external_id",
    "preview_dates",
    "catch_up",
    "catch_up_one",
    "create",
    "update",
    "delete",
    "find_owned",
    "list_for_user",
    "plan_end",
    "apply_end",
    "SubscriptionError",
    "EndPlan",
]


class SubscriptionError(ValueError):
    """Fachlicher Fehler — wird vom Router zu 4xx.

    Trägt wie ``ShareError`` einen Katalogschlüssel statt eines fertigen
    Satzes: der Service kennt den angemeldeten Benutzer nicht und damit auch
    nicht dessen Sprache. ``str(exc)`` bleibt deutsch, das ist die Fassung
    fürs Log.
    """

    def __init__(self, key: str, **params: object) -> None:
        self.key = key
        self.params = params
        super().__init__(i18n.t(key, i18n.DEFAULT_LANGUAGE, **params))

    def localized(self, lang: str) -> str:
        return i18n.t(self.key, lang, **self.params)


def today_local(now: datetime | None = None, tz_name: str = REPORT_TZ_NAME) -> date:
    """Der heutige Tag im Kalender dieses Kontos, nicht in UTC.

    Um 00:30 Ortszeit ist in UTC noch gestern. Ein Abo, das heute fällig wird,
    dürfte dann bis 02:00 nicht buchen — und wer nachts auf die Seite sieht,
    fände es nicht.

    ``tz_name`` kommt aus ``users.timezone``. Der Vorgabewert ist die alte
    Konstante, damit ein Aufruf ohne Zone sich verhält wie vorher.
    """
    return (now or datetime.now(timezone.utc)).astimezone(timezones.zone(tz_name)).date()


# --------------------------------------------------------------------------
# Reine Rechnerei
# --------------------------------------------------------------------------


def _add_months(year: int, month: int, delta: int) -> tuple[int, int]:
    """Monatsarithmetik auf dem Index, damit der Jahreswechsel kein Sonderfall ist."""
    index = year * 12 + (month - 1) + delta
    return index // 12, index % 12 + 1


def _clamped(year: int, month: int, day: int) -> date:
    """Der ``day``-te des Monats, höchstens aber dessen letzter Tag."""
    last = calendar.monthrange(year, month)[1]
    return date(year, month, min(day, last))


def due_dates(
    *,
    interval_unit: str,
    interval_count: int,
    starts_on: date,
    until: date,
    anchor_day: int | None = None,
    anchor_month: int | None = None,
    ends_on: date | None = None,
) -> list[date]:
    """Alle Fälligkeitstage von ``starts_on`` bis einschließlich ``until``.

    ``ends_on`` ist die **letzte** Fälligkeit und zählt mit; liegt sie vor
    ``until``, gewinnt sie. Ist ``anchor_day`` leer, zählt der Tag aus
    ``starts_on``; bei ``year`` gilt dasselbe für ``anchor_month``.

    Die Liste ist durch ``until`` natürlich begrenzt und wird hier bewusst
    **nicht** gedeckelt. Wie viele Buchungen daraus entstehen dürfen, ist eine
    Frage des Nachhol-Laufs und nicht der Kalenderrechnung.
    """
    if interval_count < 1:
        raise ValueError("interval_count muss mindestens 1 sein")

    horizon = until if ends_on is None else min(until, ends_on)
    if horizon < starts_on:
        return []

    out: list[date] = []
    for due in _sequence(
        interval_unit=interval_unit,
        interval_count=interval_count,
        starts_on=starts_on,
        anchor_day=anchor_day,
        anchor_month=anchor_month,
    ):
        if due > horizon:
            break
        out.append(due)
    return out


def next_due(
    *,
    interval_unit: str,
    interval_count: int,
    starts_on: date,
    after: date,
    anchor_day: int | None = None,
    anchor_month: int | None = None,
    ends_on: date | None = None,
) -> date | None:
    """Der nächste Termin **nach** ``after``, oder ``None`` wenn keiner mehr kommt.

    Dieselbe Folge wie ``due_dates()``, nur vorwärts statt bis zum Horizont —
    deshalb liegt sie als Generator darunter und nicht zweimal als Schleife.
    """
    for due in _sequence(
        interval_unit=interval_unit,
        interval_count=interval_count,
        starts_on=starts_on,
        anchor_day=anchor_day,
        anchor_month=anchor_month,
    ):
        if ends_on is not None and due > ends_on:
            return None
        if due > after:
            return due
    return None  # pragma: no cover - die Folge ist unendlich


def _sequence(
    *,
    interval_unit: str,
    interval_count: int,
    starts_on: date,
    anchor_day: int | None,
    anchor_month: int | None,
) -> Iterator[date]:
    """Die Fälligkeiten ab ``starts_on``, aufsteigend und **unbegrenzt**.

    Wer daraus liest, muss selbst abbrechen. Das ist Absicht: „bis zum
    Horizont" (``due_dates``) und „der nächste danach" (``next_due``) sind
    zwei Fragen an dieselbe Folge, und die Folge soll es nur einmal geben.
    """
    # Muss hier stehen und nicht nur beim Aufrufer: ``interval_count = 0``
    # ließe die Monatsfolge denselben Tag endlos wiederholen, und wer davon
    # den „nächsten nach heute" sucht, findet ihn nie.
    if interval_count < 1:
        raise ValueError("interval_count muss mindestens 1 sein")

    if interval_unit == UNIT_WEEK:
        # Wochen brauchen keinen Anker — der Wochentag steckt in ``starts_on``.
        step = timedelta(days=7 * interval_count)
        current = starts_on
        while True:
            yield current
            current += step

    elif interval_unit == UNIT_MONTH:
        day = anchor_day if anchor_day is not None else starts_on.day
        index = 0
        while True:
            year, month = _add_months(starts_on.year, starts_on.month, index * interval_count)
            due = _clamped(year, month, day)
            # Nur der allererste Kandidat kann vor dem Start liegen: der Anker
            # (etwa der 15.) liegt im Startmonat womöglich schon hinter uns.
            if due >= starts_on:
                yield due
            index += 1

    elif interval_unit == UNIT_YEAR:
        month = anchor_month if anchor_month is not None else starts_on.month
        day = anchor_day if anchor_day is not None else starts_on.day
        index = 0
        while True:
            due = _clamped(starts_on.year + index * interval_count, month, day)
            if due >= starts_on:
                yield due
            index += 1

    else:
        raise ValueError(f"unbekannter Rhythmus: {interval_unit!r}")


def booked_at_for(due: date, tz_name: str = REPORT_TZ_NAME) -> datetime:
    """Der Fälligkeitstag als ``booked_at``: lokale Mitternacht, in UTC abgelegt.

    Die Rundreise ist genau die, die die Monatsbalken ohnehin machen. Der
    1. März wird in Europe/Berlin als 28. Februar 23:00 UTC gespeichert und von
    ``booked_at AT TIME ZONE 'Europe/Berlin'`` wieder als 1. März gelesen — er
    landet also im März. Wer hier stattdessen UTC-Mitternacht nähme, hätte jedes
    Abo am Monatsersten einen Monat zu früh in der Auswertung.

    Deshalb ist es dieselbe Zone wie in ``reporting`` und keine eigene: eine
    zweite Festlegung wäre der Driftfall, bei dem eine Abo-Buchung vom
    Monatsersten in der einen Ansicht im März und in der anderen im Februar
    landet. Die Zone kommt aus ``users.timezone`` und wird durchgereicht.
    """
    return datetime(
        due.year, due.month, due.day, tzinfo=timezones.zone(tz_name), fold=0
    ).astimezone(timezone.utc)


# --------------------------------------------------------------------------
# Der Schlüssel, an dem die Idempotenz hängt
# --------------------------------------------------------------------------


def external_id_for(subscription_id: uuid.UUID, due: date) -> str:
    """``<abo_id>:<fälligkeitsdatum>`` — der Wert in ``transactions.external_id``.

    Der **Tag** ist der Schlüssel, nicht der Monat: derselbe Aufbau trägt damit
    wöchentliche und quartalsweise Abos ohne Sonderfall. Zusammen mit
    ``UNIQUE (user_id, source, external_id)`` ist eine doppelte Fälligkeit
    damit strukturell unmöglich — der Nachhol-Lauf darf beliebig oft und auch
    gleichzeitig starten.
    """
    return f"{subscription_id}:{due.isoformat()}"


def external_id_prefix(subscription_id: uuid.UUID) -> str:
    """Präfix für „alle Buchungen dieses Abos"."""
    return f"{subscription_id}:"


def parse_external_id(external_id: str) -> tuple[uuid.UUID, date] | None:
    """Die Gegenrichtung. ``None``, wenn der Wert nicht von einem Abo stammt.

    Toleranz statt Ausnahme: in ``external_id`` steht je nach ``source`` auch
    ein sha256 oder ein Idempotency-Key, und ein Aufrufer, der die Spalte
    durchgeht, soll daran nicht scheitern.
    """
    head, _, tail = external_id.partition(":")
    if not tail:
        return None
    try:
        return uuid.UUID(head), date.fromisoformat(tail)
    except ValueError:
        return None


# --------------------------------------------------------------------------
# Der Nachhol-Lauf
# --------------------------------------------------------------------------


def _schedule_of(obj: object) -> dict:
    """Die Rhythmus-Felder als kwargs für ``due_dates()``.

    Nimmt sowohl ein ``Subscription`` als auch das Anlege-Schema — beide
    tragen dieselben Feldnamen, und die Vorschau beim Anlegen soll durch
    dieselbe Rechnung laufen wie der spätere Lauf. Eine zweite Fassung davon
    wäre die Stelle, an der Vorschau und Wirklichkeit auseinanderlaufen.
    """
    return {
        "interval_unit": obj.interval_unit,
        "interval_count": obj.interval_count,
        "starts_on": obj.starts_on,
        "anchor_day": obj.anchor_day,
        "anchor_month": obj.anchor_month,
        "ends_on": obj.ends_on,
    }


def preview_dates(
    obj: object, *, until: date | None = None, tz_name: str = REPORT_TZ_NAME
) -> list[date]:
    """Was dieses Abo bis heute erzeugen würde — für die Anzeige beim Anlegen.

    Der eigentliche Schutz vor „Netflix seit 2019 kippt 80 Buchungen in die
    Liste": die Zahl steht vor dem Speichern auf dem Schirm, und der Mensch
    entscheidet. Eine stille Deckelung im Lauf selbst wäre schlechter — sie
    hinterließe Lücken oder Zwischenstände.
    """
    return due_dates(**_schedule_of(obj), until=until or today_local(tz_name=tz_name))


async def _booked_external_ids(session: AsyncSession, sub: Subscription) -> set[str]:
    """Die ``external_id``-Werte, die dieses Abo schon erzeugt hat.

    ``LIKE '<uuid>:%'`` ist hier unkritisch: eine UUID besteht aus Hex und
    Bindestrichen, es gibt darin kein ``%`` und kein ``_`` zu maskieren. Der
    Index über ``(user_id, source, external_id)`` grenzt vorher auf die
    Buchungen dieses Benutzers aus dieser Quelle ein.
    """
    rows = await session.scalars(
        select(Transaction.external_id).where(
            Transaction.user_id == sub.user_id,
            Transaction.source == SOURCE_SUBSCRIPTION,
            Transaction.external_id.like(f"{external_id_prefix(sub.id)}%"),
        )
    )
    return {row for row in rows if row is not None}


def _build_transaction(sub: Subscription, due: date, tz_name: str) -> Transaction:
    return Transaction(
        user_id=sub.user_id,
        booked_at=booked_at_for(due, tz_name),
        merchant=sub.booking_merchant,
        amount_cents=sub.amount_cents,
        currency=sub.currency,
        category=sub.category,
        payment_method=sub.payment_method,
        note=sub.note,
        source=SOURCE_SUBSCRIPTION,
        external_id=external_id_for(sub.id, due),
        # Nicht ``pending``: ``status`` wird in ``ledger.py`` und
        # ``reporting.py`` nirgends gefiltert, eine ``pending``-Buchung zählte
        # also voll mit und sähe nur so aus, als täte sie es nicht.
        status=STATUS_CONFIRMED,
    )


def _build_share(sub: Subscription, transaction: Transaction) -> ExpenseShare | None:
    """Der Anteil zu einer erzeugten Buchung, falls das Abo einen vorgibt.

    Bewusst **nicht** über ``shares.create_share()``: das committet selbst und
    risse den Lauf in viele Einzeltransaktionen. Die Rechenvorschrift kommt
    trotzdem von dort (``amount_for_mode``), damit es nur eine gibt. Was hier
    fehlt, ist die Verteilung auf Elemente — eine Abo-Buchung hat keine, es
    gibt also nichts zu verteilen.
    """
    if not sub.shares_automatically:
        return None
    if sub.share_mode not in MODES:
        # Ein Modus, den es nicht mehr gibt. Lieber nicht teilen als raten.
        log.warning(
            "Abo %s hat unbekannten Modus %r — Anteil übersprungen", sub.id, sub.share_mode
        )
        return None

    cents = amount_for_mode(sub.share_mode, transaction.amount_cents)
    if cents == 0:
        # ``expense_shares`` verbietet die Null per CHECK, und ein Anteil über
        # 0 Cent wäre auch inhaltlich keine Abmachung.
        return None

    return ExpenseShare(
        transaction_id=transaction.id,
        owner_id=sub.user_id,
        counterpart_id=sub.share_counterpart_id,
        amount_cents=cents,
        mode=sub.share_mode,
    )


async def catch_up_one(
    session: AsyncSession,
    sub: Subscription,
    *,
    today: date | None = None,
    tz_name: str = REPORT_TZ_NAME,
) -> list[Transaction]:
    """Bucht alles, was bei diesem Abo offen ist. Idempotent.

    Was fehlt, ist die Differenz aus ``due_dates()`` und den vorhandenen
    ``external_id``-Werten. Beim Anlegen greift zusätzlich der Unique-Index —
    zwei gleichzeitige Läufe (zwei Tabs, zwei Geräte) sind damit kein
    Sonderfall, sondern erzeugen einen IntegrityError, der hier geschluckt
    wird. Genau dieselbe Behandlung wie beim Wettlauf um einen
    ``Idempotency-Key`` in ``expenses.create_expense``.
    """
    today = today or today_local(tz_name=tz_name)
    fällig = due_dates(**_schedule_of(sub), until=today)
    if not fällig:
        return []

    vorhanden = await _booked_external_ids(session, sub)
    offen = [d for d in fällig if external_id_for(sub.id, d) not in vorhanden]
    if not offen:
        return []

    if len(offen) > MAX_BOOKINGS_PER_RUN:
        log.error(
            "Abo %s (%r) hätte %d Buchungen offen — mehr als %d. "
            "Nichts gebucht; vermutlich steht starts_on (%s) falsch.",
            sub.id,
            sub.name,
            len(offen),
            MAX_BOOKINGS_PER_RUN,
            sub.starts_on,
        )
        return []

    erzeugt: list[Transaction] = []
    for due in offen:
        transaction = _build_transaction(sub, due, tz_name)
        try:
            # SAVEPOINT: ein Zusammenstoß betrifft nur diese eine Fälligkeit
            # und reißt nicht die übrigen mit.
            async with session.begin_nested():
                session.add(transaction)
                await session.flush()
        except IntegrityError:
            log.info("Abo %s: %s war schon gebucht", sub.id, due)
            continue

        share = _build_share(sub, transaction)
        if share is not None:
            try:
                async with session.begin_nested():
                    session.add(share)
                    await session.flush()
            except IntegrityError:
                log.warning("Abo %s: Anteil zu %s ließ sich nicht anlegen", sub.id, due)

        erzeugt.append(transaction)

    await session.commit()
    if erzeugt:
        log.info("Abo %s (%r): %d Buchungen nachgeholt", sub.id, sub.name, len(erzeugt))
    return erzeugt


async def catch_up(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    today: date | None = None,
    tz_name: str = REPORT_TZ_NAME,
) -> list[Transaction]:
    """Alle aktiven Abos eines Benutzers nachholen.

    Läuft als BackgroundTask nach der Antwort — dieselbe Naht wie die
    Retention nach dem Upload. Es gibt in dieser App keinen Scheduler, und es
    braucht auch keinen: weil die Fälligkeiten abgeleitet und die Schlüssel
    eindeutig sind, holt der nächste Aufruf nach, was liegengeblieben ist. Ein
    LXC, der drei Tage aus war, bucht beim ersten Seitenaufruf korrekt datiert
    nach.
    """
    today = today or today_local(tz_name=tz_name)
    subs = list(
        await session.scalars(
            select(Subscription).where(
                Subscription.user_id == user_id, Subscription.active.is_(True)
            )
        )
    )

    erzeugt: list[Transaction] = []
    for sub in subs:
        erzeugt.extend(await catch_up_one(session, sub, today=today, tz_name=tz_name))
    return erzeugt


def next_due_for(
    sub: Subscription, *, after: date | None = None, tz_name: str = REPORT_TZ_NAME
) -> date | None:
    """Der nächste Termin dieses Abos. ``None``, wenn es pausiert oder ausgelaufen ist."""
    if not sub.active:
        return None
    return next_due(**_schedule_of(sub), after=after or today_local(tz_name=tz_name))


async def open_counts(
    session: AsyncSession,
    user_id: uuid.UUID,
    subs: Sequence[Subscription],
    *,
    today: date | None = None,
    tz_name: str = REPORT_TZ_NAME,
) -> dict[uuid.UUID, int]:
    """Wie viele Fälligkeiten je Abo noch offen sind — in **einer** Abfrage.

    Die Liste zeigt bis zu einem Dutzend Abos; je eines abzufragen wäre ein
    Dutzend Roundtrips für eine Zahl, die man ohnehin nur nebenbei liest.
    """
    if not subs:
        return {}

    today = today or today_local(tz_name=tz_name)
    rows = await session.scalars(
        select(Transaction.external_id).where(
            Transaction.user_id == user_id,
            Transaction.source == SOURCE_SUBSCRIPTION,
        )
    )
    gebucht: dict[uuid.UUID, set[date]] = {}
    for row in rows:
        parsed = parse_external_id(row or "")
        if parsed is not None:
            gebucht.setdefault(parsed[0], set()).add(parsed[1])

    out: dict[uuid.UUID, int] = {}
    for sub in subs:
        if not sub.active:
            out[sub.id] = 0
            continue
        fällig = due_dates(**_schedule_of(sub), until=today)
        vorhanden = gebucht.get(sub.id, set())
        out[sub.id] = sum(1 for d in fällig if d not in vorhanden)
    return out


def icon_letter(name: str) -> str:
    """Der Buchstabe auf der Kachel — das erste Zeichen, das eines ist."""
    for char in name:
        if char.isalnum():
            return char.upper()
    return "?"


def icon_hue(name: str) -> int:
    """Ein stabiler Farbton (0–359) aus dem Namen.

    Bewusst über ``sha256`` und **nicht** über Pythons ``hash()``: das ist für
    ``str`` pro Prozess zufällig gesalzen (PYTHONHASHSEED), die Kachelfarbe
    wechselte also bei jedem Neustart des Containers. Ein Wiedererkennungswert,
    der sich beim Deploy ändert, ist keiner.
    """
    digest = hashlib.sha256(name.strip().casefold().encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % 360


def is_running(
    sub: Subscription, *, on: date | None = None, tz_name: str = REPORT_TZ_NAME
) -> bool:
    """Ob dieses Abo gerade läuft — nicht pausiert und nicht ausgelaufen."""
    on = on or today_local(tz_name=tz_name)
    return sub.active and (sub.ends_on is None or sub.ends_on >= on)


def monthly_cents(sub: Subscription) -> int:
    """Der Betrag dieses Abos auf einen Monat gerechnet.

    Bei Monaten und Jahren ist das exakt, bei Wochen eine **Näherung**: ein
    Monat hat 52/12 Wochen, also mal 4,33. Wer wöchentlich zahlt, zahlt in
    einem langen Monat fünfmal — die Kennzahl beantwortet „womit muss ich
    ungefähr rechnen", nicht „was wird diesen Monat abgebucht". Die echten
    Zahlen stehen in der Auswertung, die über die tatsächlichen Buchungen
    rechnet.
    """
    betrag = Decimal(sub.amount_cents)
    teiler = Decimal(sub.interval_count)
    if sub.interval_unit == UNIT_MONTH:
        return round_half_up(betrag / teiler)
    if sub.interval_unit == UNIT_YEAR:
        return round_half_up(betrag / (teiler * 12))
    if sub.interval_unit == UNIT_WEEK:
        return round_half_up(betrag * 52 / (teiler * 12))
    return 0  # pragma: no cover - ein Rhythmus, den das Schema nicht durchlässt


def monthly_totals(
    subs: Sequence[Subscription], *, on: date | None = None
) -> list[tuple[str, int, int]]:
    """Monatliche Summe je Währung: ``(currency, ausgaben, einnahmen)``.

    Getrennt nach Währung und **nicht** addiert — dieselbe Regel wie auf der
    Auswertungsseite: eine Summe über verschiedene Währungen ist eine Zahl
    ohne Bedeutung. Ausgaben und Einnahmen stehen getrennt, weil ein Gehalt
    als Abo sonst die Fixkosten kleinrechnete.

    Zurück kommen Ausgaben als **positive** Zahl — die Seite fragt „was geht
    jeden Monat raus", und dort ist ein Minuszeichen nur Lärm. Dieselbe
    Drehung wie in den Aggregaten der Auswertung.
    """
    nach_währung: dict[str, list[int]] = {}
    for sub in subs:
        if not is_running(sub, on=on):
            continue
        cents = monthly_cents(sub)
        eintrag = nach_währung.setdefault(sub.currency, [0, 0])
        if cents < 0:
            eintrag[0] += -cents
        else:
            eintrag[1] += cents

    # Die Leitwährung zuerst: die mit den meisten laufenden Abos.
    zähler: dict[str, int] = {}
    for sub in subs:
        if is_running(sub, on=on):
            zähler[sub.currency] = zähler.get(sub.currency, 0) + 1

    return [
        (währung, werte[0], werte[1])
        for währung, werte in sorted(
            nach_währung.items(), key=lambda kv: (-zähler.get(kv[0], 0), kv[0])
        )
    ]


async def catch_up_task(user_id: uuid.UUID, tz_name: str = REPORT_TZ_NAME) -> None:
    """BackgroundTask-Einstieg: öffnet eine eigene Session.

    Wie bei der Retention — die Session des Requests ist geschlossen, wenn der
    Task läuft. Fehler landen im Log und nicht beim Benutzer: sein Seitenaufruf
    ist längst beantwortet, und ein Abo, das diesmal nicht durchlief, wird beim
    nächsten Mal nachgeholt.

    ``tz_name`` kommt als Wert mit und wird nicht hier nachgeladen: der
    Aufrufer hat den Benutzer ohnehin in der Hand, und ein zweiter SELECT nach
    derselben Zeile wäre eine Abfrage pro Seitenaufruf für ein Textfeld.
    """
    from app.db.session import get_sessionmaker

    try:
        async with get_sessionmaker()() as session:
            await catch_up(session, user_id, tz_name=tz_name)
    except Exception:  # pragma: no cover - Sicherheitsnetz
        log.exception("Nachhol-Lauf für Benutzer %s fehlgeschlagen", user_id)


# --------------------------------------------------------------------------
# Verwalten
# --------------------------------------------------------------------------


async def find_owned(
    session: AsyncSession, subscription_id: uuid.UUID, user_id: uuid.UUID
) -> Subscription | None:
    """Ein eigenes Abo, oder ``None``. Eigentümerfilter in der Query, wie überall."""
    return await session.scalar(
        select(Subscription).where(
            Subscription.id == subscription_id, Subscription.user_id == user_id
        )
    )


async def list_for_user(
    session: AsyncSession, user_id: uuid.UUID, *, include_inactive: bool = True
) -> list[Subscription]:
    query = select(Subscription).where(Subscription.user_id == user_id)
    if not include_inactive:
        query = query.where(Subscription.active.is_(True))
    # Aktive zuerst, dann alphabetisch — die Seite ist ein Gitter, keine
    # Chronik, und man sucht darin nach dem Namen.
    query = query.order_by(Subscription.active.desc(), Subscription.name)
    return list(await session.scalars(query))


async def create(session: AsyncSession, user_id: uuid.UUID, **fields: object) -> Subscription:
    sub = Subscription(user_id=user_id, **fields)
    session.add(sub)
    await session.commit()
    await session.refresh(sub)
    log.info("Abo %s angelegt: %r", sub.id, sub.name)
    return sub


async def update(session: AsyncSession, sub: Subscription, **fields: object) -> Subscription:
    """Ändert die Regel. Wirkt ab der **nächsten** Fälligkeit.

    Bereits erzeugte Buchungen bleiben unangetastet — auch bei einer
    Preisänderung. Sie sind abgeschlossene Datensätze, und sie sind zugleich
    die Preishistorie dieses Abos.
    """
    for key, value in fields.items():
        setattr(sub, key, value)
    await session.commit()
    await session.refresh(sub)
    return sub


async def delete(session: AsyncSession, sub: Subscription) -> None:
    """Löscht die Regel, **nicht** die daraus entstandenen Buchungen.

    Die Buchungen haben stattgefunden; sie zu löschen, weil man die Vorlage
    wegwirft, schrumpfte rückwirkend jeden betroffenen Monat. Wer sie loswerden
    will, setzt vorher ein Enddatum — dafür gibt es ``plan_end``.
    """
    await session.delete(sub)
    await session.commit()
    log.info("Abo %s gelöscht (Buchungen bleiben)", sub.id)


# --------------------------------------------------------------------------
# Kündigen, auch rückwirkend
# --------------------------------------------------------------------------

# Warum eine Buchung nicht mit weggeräumt werden darf.
BLOCK_SETTLED_SHARE = "settled_share"
BLOCK_ATTACHMENT = "attachment"


@dataclass(frozen=True)
class EndPlan:
    """Was das Setzen von ``ends_on`` anrichten würde.

    Rückwirkend zu kündigen heißt, dass die App Buchungen zurücknimmt, die sie
    selbst erzeugt hat. Das ist vertretbar — sie hat sie auf die Annahme hin
    angelegt, der Vertrag laufe noch —, aber nur mit Vorschau: die Zahl steht
    vor dem Klick auf dem Schirm.
    """

    ends_on: date
    removable: list[Transaction] = field(default_factory=list)
    blocked: list[tuple[Transaction, str]] = field(default_factory=list)

    @property
    def removable_cents(self) -> int:
        return sum(t.amount_cents for t in self.removable)


def _block_reason(transaction: Transaction) -> str | None:
    """Warum diese Buchung stehenbleiben muss — oder ``None``.

    Beides sind Spuren **von Menschen** an einer Maschinenbuchung, und ab da
    ist sie nicht mehr bloß eine Behauptung der App:

    * ein ausgeglichener Anteil heißt, dass echtes Geld geflossen ist;
    * ein angehängter Beleg heißt, dass jemand die Rechnung dazugelegt hat —
      und weil ``attachments.transaction_id`` ``ON DELETE SET NULL`` ist, käme
      der Beleg beim Löschen als ungebucht nach ``/pruefen`` zurück.
    """
    if any(share.is_settled for share in transaction.shares):
        return BLOCK_SETTLED_SHARE
    if transaction.attachments:
        return BLOCK_ATTACHMENT
    return None


async def plan_end(session: AsyncSession, sub: Subscription, ends_on: date) -> EndPlan:
    """Welche Buchungen ein Enddatum entfernen würde — ohne etwas zu tun."""
    rows = list(
        await session.scalars(
            select(Transaction).where(
                Transaction.user_id == sub.user_id,
                Transaction.source == SOURCE_SUBSCRIPTION,
                Transaction.external_id.like(f"{external_id_prefix(sub.id)}%"),
            )
        )
    )

    plan = EndPlan(ends_on=ends_on)
    for transaction in rows:
        parsed = parse_external_id(transaction.external_id or "")
        if parsed is None:
            continue
        # Der Fälligkeitstag aus dem Schlüssel, nicht ``booked_at``: er ist
        # exakt der Kalendertag, um den es geht, und braucht keine Umrechnung.
        _, due = parsed
        if due <= ends_on:
            continue
        reason = _block_reason(transaction)
        if reason is None:
            plan.removable.append(transaction)
        else:
            plan.blocked.append((transaction, reason))

    plan.removable.sort(key=lambda t: t.booked_at)
    plan.blocked.sort(key=lambda pair: pair[0].booked_at)
    return plan


async def apply_end(
    session: AsyncSession,
    sub: Subscription,
    ends_on: date,
    *,
    keep_ids: set[uuid.UUID] | None = None,
) -> EndPlan:
    """Setzt ``ends_on`` und räumt die Buchungen danach weg.

    ``keep_ids`` lässt einzelne stehen — für den Fall „zu spät gekündigt, aber
    die Abbuchung im Juli ist wirklich passiert". Blockierte Buchungen bleiben
    ohnehin.
    """
    if ends_on < sub.starts_on:
        raise SubscriptionError("error.subscription_end_before_start")

    plan = await plan_end(session, sub, ends_on)
    keep = keep_ids or set()

    entfernt = 0
    for transaction in plan.removable:
        if transaction.id in keep:
            continue
        # ORM-Delete statt Bulk: die Anteile hängen als delete-orphan daran
        # und sollen mitgehen, ohne dass die Session ein veraltetes Bild behält.
        await session.delete(transaction)
        entfernt += 1

    sub.ends_on = ends_on
    await session.commit()
    log.info(
        "Abo %s endet am %s — %d Buchungen entfernt, %d blockiert",
        sub.id,
        ends_on,
        entfernt,
        len(plan.blocked),
    )
    return plan
