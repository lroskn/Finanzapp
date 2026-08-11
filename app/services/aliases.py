"""Wörterbuch: Bon-Bezeichnung → Kategorie.

Zwei Aufgaben, sauber getrennt:

``normalize()`` macht aus dem, was auf dem Bon steht, den Schlüssel, unter dem
nachgeschlagen wird. Diese Funktion ist die **einzige** Stelle, an der das
passieren darf — ein Eintrag, der mit anderen Regeln geschrieben wurde als
gesucht wird, ist unauffindbar und sieht in der Tabelle trotzdem richtig aus.

Der Rest schlägt nach und schreibt fort. Angezeigt wird immer der Rohtext vom
Beleg, nicht der normalisierte Schlüssel.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field

from sqlalchemy import Text, and_, cast, func, or_, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app import i18n
from app.db.base import utcnow
from app.db.uuid7 import uuid7
from app.models.product_alias import ORIGIN_MANUAL, ProductAlias

log = logging.getLogger(__name__)

# Ab hier gilt ein Trigram-Treffer als vorschlagswürdig. pg_trgm liefert 0..1;
# der eingebaute Default von 0.30 ist für Artikelnamen zu locker und bringt
# Unsinn nach oben. Nebeneffekt von 0.45: sehr kurze Namen ("TOM") matchen gar
# nicht mehr unscharf — bei drei Zeichen ist jeder Verleser zu riskant.
SIMILARITY_THRESHOLD = 0.45

# Mehr Vorschläge helfen beim Prüfen nicht, sie kosten nur Blickzeit.
SUGGESTION_LIMIT = 5

# Thermodrucker sind bei Umlauten inkonsistent: derselbe Artikel erscheint mal
# als MÜSLI, mal als MUESLI. Ungefaltet wären das zwei Wörterbuch-Einträge für
# dasselbe Produkt. ß erledigt bereits str.upper() ("ß".upper() == "SS"),
# steht hier aber mit drin, damit die Regel vollständig ablesbar ist.
_UMLAUT_FOLD = str.maketrans({"Ä": "AE", "Ö": "OE", "Ü": "UE", "ß": "SS"})

# Nur an den Rändern. Innen liegende Zeichen gehören zum Namen: der Punkt in
# "COCA-COLA 0.5L" oder das Prozentzeichen in "MILCH 1,5%" sind Teil der
# Identität des Produkts, der Punkt in "SCH." ist nur Abkürzungsrest.
_EDGE_PUNCTUATION = " .,;:-_*"

_WHITESPACE = re.compile(r"\s+")


def normalize(raw: str) -> str:
    """Bon-Bezeichnung → Wörterbuch-Schlüssel.

    NFKC → Großbuchstaben → Umlaute falten → Whitespace-Ketten zu einem
    Leerzeichen → Satzzeichen an den Rändern weg.

    Gibt ``""`` zurück, wenn nichts Verwertbares übrig bleibt. Aufrufer, die
    schreiben, müssen das abfangen; Aufrufer, die lesen, finden dann nichts.
    """
    # NFKC zuerst: ein zerlegtes "A + Trema" wird zu U+00C4 zusammengezogen und
    # von der Fold-Tabelle unten überhaupt erst getroffen.
    text = unicodedata.normalize("NFKC", raw)
    text = text.upper().translate(_UMLAUT_FOLD)
    text = _WHITESPACE.sub(" ", text)
    return text.strip(_EDGE_PUNCTUATION)


async def resolve_many(
    session: AsyncSession,
    raw_names: Iterable[str],
    *,
    merchant: str | None = None,
) -> dict[str, ProductAlias]:
    """Schlägt viele Bezeichnungen auf einmal nach.

    Ein einziges SELECT, nicht eines pro Position — die Prüfseite löst einen
    ganzen Beleg auf, und 25 Rundreisen zur DB wären dort sofort spürbar.

    Der Schlüssel im Ergebnis ist der **normalisierte** Name; wer den Rohtext
    zurückbraucht, behält ihn selbst. Nicht gefundene Namen fehlen im Dict.
    Unbestätigte Einträge (``confirmed_at IS NULL``) kommen mit — ob ein
    Vorschlag gut genug ist, entscheidet die Oberfläche, nicht der Lookup.
    """
    keys = {key for key in (normalize(name) for name in raw_names) if key}
    if not keys:
        return {}

    scope = ProductAlias.merchant.is_(None)
    if merchant is not None:
        scope = or_(scope, ProductAlias.merchant == merchant)

    rows = await session.scalars(
        select(ProductAlias).where(ProductAlias.raw_name.in_(keys), scope)
    )

    found: dict[str, ProductAlias] = {}
    for alias in rows:
        previous = found.get(alias.raw_name)
        # Händlerspezifisch schlägt global. Explizit entschieden statt über
        # ORDER BY: die Reihenfolge, in der Postgres die Zeilen liefert, ist
        # ohne Sortierung nicht zugesichert.
        if previous is None or (previous.merchant is None and alias.merchant is not None):
            found[alias.raw_name] = alias

    return found


async def resolve(
    session: AsyncSession,
    raw_name: str,
    *,
    merchant: str | None = None,
) -> ProductAlias | None:
    """Einzelnachschlag. Delegiert, damit die Vorrangregel nur einmal existiert."""
    key = normalize(raw_name)
    if not key:
        return None
    return (await resolve_many(session, [key], merchant=merchant)).get(key)


@dataclass(frozen=True, slots=True)
class Suggestion:
    """Ein unscharfer Treffer samt Trigram-Ähnlichkeit (0..1)."""

    alias: ProductAlias
    score: float


@dataclass(frozen=True, slots=True)
class Lookup:
    """Ergebnis für eine Belegposition.

    ``exact`` setzt die Kategorie und ist deshalb **immer bestätigt**.
    ``suggestions`` setzt ausdrücklich nichts — Vorschläge gehören auf die
    Prüfseite und warten auf einen Klick. Eine falsche Zuordnung kategorisiert
    still falsch, und still ist hier das Problem: einen Nicht-Treffer siehst du
    sofort.
    """

    key: str
    exact: ProductAlias | None = None
    suggestions: tuple[Suggestion, ...] = field(default_factory=tuple)

    @property
    def is_resolved(self) -> bool:
        return self.exact is not None


async def suggest_many(
    session: AsyncSession,
    raw_names: Iterable[str],
    *,
    merchant: str | None = None,
    threshold: float = SIMILARITY_THRESHOLD,
    limit: int = SUGGESTION_LIMIT,
) -> dict[str, tuple[Suggestion, ...]]:
    """Unscharfe Treffer über Trigram-Ähnlichkeit, für viele Namen auf einmal.

    Fängt OCR-Verleser ab: ``BADEJUNCE SCH`` findet ``BADEJUNGE SCH``. Ohne
    das würdest du dasselbe Produkt wieder und wieder von Hand einsortieren —
    und beim Speichern ein zweites Mal ins Wörterbuch schreiben, womit sich
    der Verleser dort dauerhaft einnistet.

    Eine Abfrage für alle Namen: ``unnest`` erzeugt die Namensspalte, und die
    Ähnlichkeitsschwelle ist die JOIN-Bedingung — sie *ist* hier die
    Verknüpfung, es gibt keine gemeinsame Spalte. Absteigend sortiert und auf
    ``limit`` gekürzt wird pro Name in Python, weil das über eine
    LATERAL-Konstruktion nur unleserlicher würde.
    """
    keys = sorted({key for key in (normalize(name) for name in raw_names) if key})
    if not keys:
        return {}

    # render_derived(), damit die Spalte im SQL einen Namen bekommt und
    # referenzierbar ist — sonst steht dort ein anonymes unnest().
    needles = (
        func.unnest(cast(keys, ARRAY(Text))).table_valued("key").render_derived(name="needle")
    )
    score = func.similarity(ProductAlias.raw_name, needles.c.key)

    scope = ProductAlias.merchant.is_(None)
    if merchant is not None:
        scope = or_(scope, ProductAlias.merchant == merchant)

    rows = await session.execute(
        select(needles.c.key, ProductAlias, score.label("score"))
        .select_from(needles)
        .join(ProductAlias, and_(scope, score >= threshold))
    )

    grouped: dict[str, list[Suggestion]] = {}
    for key, alias, value in rows:
        grouped.setdefault(key, []).append(Suggestion(alias=alias, score=float(value)))

    return {
        key: tuple(
            # raw_name als zweites Kriterium: bei gleicher Ähnlichkeit sonst
            # keine feste Reihenfolge, und die Prüfseite zeigte den obersten
            # Vorschlag mal so, mal anders an.
            sorted(matches, key=lambda s: (-s.score, s.alias.raw_name))[:limit]
        )
        for key, matches in grouped.items()
    }


async def lookup_many(
    session: AsyncSession,
    raw_names: Iterable[str],
    *,
    merchant: str | None = None,
    threshold: float = SIMILARITY_THRESHOLD,
    limit: int = SUGGESTION_LIMIT,
) -> dict[str, Lookup]:
    """Was die Prüfseite pro Beleg braucht: exakte Treffer, sonst Vorschläge.

    Unscharf gesucht wird **nur** für Positionen ohne exakten Treffer. Das
    begrenzt sich von selbst: anfangs fehlt vieles, aber das Wörterbuch ist
    klein; später ist es groß, aber es fehlt kaum noch etwas.

    **Unbestätigt heißt Vorschlag, auch bei exakter Schreibweise.** Ein Eintrag
    mit ``confirmed_at IS NULL`` ist genau das, was CLAUDE.md unter „Vorschlag"
    versteht — er kommt hier deshalb nicht als ``exact`` zurück, sondern fällt
    in die unscharfe Suche und erscheint dort als Vorschlag mit Ähnlichkeit 1,0
    (``similarity(x, x)`` ist auch bei kurzen Namen exakt 1). Ohne diese
    Trennung setzte eine LLM-Vermutung die Kategorie so, als hätte ein Mensch
    sie abgesegnet — und das ist der stille Fehler, den das ganze
    Bestätigungskonzept verhindern soll.
    """
    keys = {key for key in (normalize(name) for name in raw_names) if key}
    if not keys:
        return {}

    resolved = await resolve_many(session, keys, merchant=merchant)
    exact = {key: alias for key, alias in resolved.items() if alias.confirmed_at is not None}

    misses = keys - exact.keys()
    suggestions = (
        await suggest_many(
            session, misses, merchant=merchant, threshold=threshold, limit=limit
        )
        if misses
        else {}
    )

    return {
        key: Lookup(
            key=key,
            exact=exact.get(key),
            suggestions=suggestions.get(key, ()),
        )
        for key in keys
    }


async def upsert(
    session: AsyncSession,
    raw_name: str,
    category: str,
    *,
    merchant: str | None = None,
    origin: str = ORIGIN_MANUAL,
    confirmed: bool = True,
    lang: str = i18n.DEFAULT_LANGUAGE,
) -> ProductAlias:
    """Legt einen Eintrag an oder schreibt ihn fort.

    ``confirmed=False`` markiert einen Vorschlag (``confirmed_at`` bleibt NULL)
    und **überschreibt niemals einen bereits bestätigten Eintrag** — sonst
    würde ein Durchlauf der LLM-Klassifizierung deine Handarbeit plattmachen.
    In dem Fall kommt der bestehende Eintrag unverändert zurück.

    ``lang`` beschriftet nur die Fehlermeldung — der Eintrag selbst ist
    sprachneutral. Das Wörterbuch gehört allen Benutzern gemeinsam, und was
    darin steht, hat ein Mensch getippt.
    """
    key = normalize(raw_name)
    if not key:
        raise ValueError(i18n.t("error.alias_empty", lang, name=repr(raw_name)))

    now = utcnow()
    values = {
        "id": uuid7(),
        "merchant": merchant,
        "raw_name": key,
        "category": category,
        "origin": origin,
        "confirmed_at": now if confirmed else None,
    }

    # Bei partiellen Indizes muss ON CONFLICT das Prädikat mitnennen, sonst
    # findet Postgres den Index nicht und wirft. Zwei Zweige, weil die beiden
    # Indizes unterschiedliche Spalten abdecken.
    if merchant is None:
        conflict = {
            "index_elements": ["raw_name"],
            "index_where": ProductAlias.merchant.is_(None),
        }
    else:
        conflict = {
            "index_elements": ["merchant", "raw_name"],
            "index_where": ProductAlias.merchant.is_not(None),
        }

    stmt = (
        pg_insert(ProductAlias)
        .values(**values)
        .on_conflict_do_update(
            **conflict,
            set_={
                "category": category,
                "origin": origin,
                "confirmed_at": now if confirmed else None,
                # onupdate aus dem TimestampMixin greift bei ON CONFLICT nicht,
                # das ist kein ORM-UPDATE. Also von Hand.
                "updated_at": now,
            },
            # Nur gesetzt, wenn wir einen Vorschlag schreiben: dann darf ein
            # bestätigter Eintrag nicht angefasst werden.
            where=None if confirmed else ProductAlias.confirmed_at.is_(None),
        )
        .returning(ProductAlias)
    )

    alias = (await session.scalars(stmt)).one_or_none()

    if alias is None:
        # DO UPDATE ... WHERE hat nicht gegriffen: es gibt den Eintrag bereits
        # und er ist bestätigt. Kein Fehlerfall, genau die gewollte Schonung.
        await session.rollback()
        existing = await resolve(session, key, merchant=merchant)
        if existing is None:  # pragma: no cover - wäre ein Widerspruch zum Konflikt
            raise RuntimeError(f"Konflikt auf {key!r}, aber kein Eintrag auffindbar")
        log.info("Vorschlag für %r verworfen, bestätigter Eintrag bleibt", key)
        return existing

    await session.commit()
    await session.refresh(alias)
    return alias


async def known_categories(session: AsyncSession) -> list[str]:
    """Das Kategorienvokabular, alphabetisch — **nur aus bestätigten Einträgen**.

    Zwei Aufrufer, dieselbe Erwartung: die Prüfseite bietet die Liste als
    ``datalist`` an, und die LLM-Klassifizierung macht daraus das ``enum``, das
    die Modellantwort begrenzt. Beide wollen wissen, welche Kategorien es
    *gibt* — und das entscheidet ein Mensch, nicht das Modell.

    Zählte man unbestätigte Einträge mit, setzte sich das Modell nach einem
    einzigen Durchlauf sein eigenes Vokabular und wäre beim nächsten Mal darauf
    festgenagelt. Genau so ist es hier passiert: aus fünf Vorschlägen wurden
    fünf Kategorien, darunter eine falsche, und keine davon hatte jemand
    abgesegnet.

    Es bleibt kein Pflichtvokabular für Menschen — wer auf der Prüfseite etwas
    Neues tippt, legt damit eine neue Kategorie an und bestätigt sie im selben
    Zug.
    """
    rows = await session.scalars(
        select(ProductAlias.category)
        .where(ProductAlias.confirmed_at.is_not(None))
        .distinct()
        .order_by(ProductAlias.category)
    )
    return list(rows)
