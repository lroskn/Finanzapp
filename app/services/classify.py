"""Unbekannte Bon-Bezeichnungen ins Wörterbuch vorschlagen.

Der letzte Schritt des Fahrplans: was der Zeilenparser findet, der
Wörterbuch-Lookup aber nicht auflöst, geht als Textliste an ein Sprachmodell
und kommt als **Vorschlag** zurück.

Drei Eigenschaften, die zusammen dafür sorgen, dass das ungefährlich ist:

* Geschrieben wird mit ``origin='llm'`` und ``confirmed=False``. Die
  ``DO UPDATE ... WHERE confirmed_at IS NULL``-Klausel in ``upsert()`` schützt
  dabei jede Handarbeit — ein Durchlauf hier kann nichts plattmachen, was ein
  Mensch bestätigt hat.
* Unbestätigte Einträge lösen nicht auf: ``lookup_many()`` gibt sie als
  Vorschlag zurück, nicht als ``exact``. Auf der Prüfseite ist ein
  LLM-Vorschlag damit ein Knopf, kein gesetztes Feld.
* Deshalb braucht dieser Schritt **keinen neuen Lesepfad**. Er schreibt in die
  Tabelle, die die Prüfseite ohnehin schon abfragt.

Es verlassen ausschließlich Bezeichnungen und der Händlername das Haus — kein
Bild, kein Betrag, kein Zeitpunkt. Siehe ``app/llm/base.py``.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession

from app import i18n
from app.llm.base import Classifier, get_classifier
from app.models.product_alias import ORIGIN_LLM, ProductAlias
from app.services import aliases as alias_service

log = logging.getLogger(__name__)


class ClassifierUnavailable(RuntimeError):
    """Kein Klassifizierer konfiguriert (``ANTHROPIC_API_KEY`` fehlt).

    Trägt den Katalogschlüssel statt eines fertigen Satzes; die Sprache kennt
    erst der Router. Siehe ``booking.SumMismatch`` — dieselbe Aufteilung.
    """

    KEY = "error.classifier_unavailable"

    def localized(self, lang: str) -> str:
        return i18n.t(self.KEY, lang)


@dataclass(slots=True)
class ClassifyReport:
    """Was ein Durchlauf getan hat.

    ``skipped`` und ``undecided`` sind absichtlich getrennt: das erste heißt
    „stand schon in der Tabelle", das zweite „das Modell wusste es nicht". Nur
    das zweite ist ein Grund, die Kategorienliste zu überdenken.
    """

    requested: int = 0
    skipped: int = 0
    undecided: int = 0
    model: str | None = None
    written: list[ProductAlias] = field(default_factory=list)

    @property
    def classified(self) -> int:
        return len(self.written)


async def classify_unknown(
    session: AsyncSession,
    raw_names: Iterable[str],
    *,
    merchant: str | None = None,
    classifier: Classifier | None = None,
) -> ClassifyReport:
    """Schlägt Kategorien für alles vor, was noch nicht im Wörterbuch steht.

    Übersprungen wird jede Bezeichnung, zu der es **irgendeinen** Eintrag gibt
    — auch einen unbestätigten. Ein zweiter Durchlauf über dieselben Belege
    kostet damit nichts, und ein bereits abgelehnter Vorschlag wird nicht
    stur neu erzeugt. Wer neu klassifizieren will, löscht den Eintrag.

    ``merchant`` ist **nur ein Hinweis an das Modell** und wirkt zusätzlich auf
    die Übersprung-Prüfung (ein händlerspezifischer Eintrag zählt als bekannt).
    Geschrieben wird trotzdem global — siehe unten.
    """
    engine = classifier if classifier is not None else get_classifier()
    if engine.name == "noop":
        raise ClassifierUnavailable(ClassifierUnavailable.KEY)

    # Reihenfolge stabil halten (dict statt set): das Modell antwortet in
    # Eingabereihenfolge, und ein reproduzierbarer Aufruf ist leichter zu
    # prüfen als ein zufällig sortierter.
    keys = list(
        dict.fromkeys(key for key in (alias_service.normalize(n) for n in raw_names) if key)
    )
    report = ClassifyReport(requested=len(keys), model=engine.name)
    if not keys:
        return report

    known = await alias_service.resolve_many(session, keys, merchant=merchant)
    todo = [key for key in keys if key not in known]
    report.skipped = len(keys) - len(todo)
    if not todo:
        return report

    categories = await alias_service.known_categories(session)
    results = await engine.classify(todo, categories=categories, merchant=merchant)

    # Nach normalisiertem Namen zuordnen, nicht nach Position: ein Modell, das
    # eine Zeile verschluckt, würde sonst alle folgenden Kategorien um eins
    # verschieben — und das fiele nirgends auf.
    by_key = {alias_service.normalize(r.raw_name): r.category for r in results}

    for key in todo:
        category = by_key.get(key)
        if not category:
            report.undecided += 1
            continue
        alias = await alias_service.upsert(
            session,
            key,
            category,
            # Geschrieben wird **global**, obwohl der Händler als Hinweis
            # mitging. Ein Eintrag gilt erst mal überall und wird nur dann
            # händlerspezifisch, wenn wirklich eine Kollision auftaucht —
            # dieselbe Regel, nach der die Prüfseite bestätigte Einträge
            # anlegt (`merchant: null`).
            #
            # Andernfalls entstünde bei jedem Klick auf einen Vorschlag eine
            # Karteileiche: das LLM schriebe (Lidl, X), der Mensch bestätigt
            # über POST /api/aliases das globale (NULL, X), und die erste Zeile
            # bliebe unbestätigt für immer in der Tabelle stehen.
            merchant=None,
            origin=ORIGIN_LLM,
            confirmed=False,
        )
        report.written.append(alias)

    log.info(
        "Klassifizierung: %d angefragt, %d bekannt, %d vorgeschlagen, %d offen",
        report.requested,
        report.skipped,
        report.classified,
        report.undecided,
    )
    return report
