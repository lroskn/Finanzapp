"""Die Naht zum Sprachmodell — Vertrag, Platzhalter, Auswahl.

Hier steht bewusst keine Anbieterlogik. Was hier steht, ist der Vertrag: ein
Klassifizierer bekommt Bon-Bezeichnungen und die Liste erlaubter Kategorien und
gibt pro Bezeichnung eine Kategorie zurück — oder ``None``, wenn er es nicht
weiß.

Dieselbe Bauweise wie ``app/ocr/base.py``, und aus demselben Grund: die App
muss ohne den Dienst vollständig weiterlaufen. Ohne ``ANTHROPIC_API_KEY``
greift ``NoopClassifier``, die Klassifizierung meldet „nichts getan" und alles
andere funktioniert wie vorher.

**Was das Haus verlässt, sind ausschließlich Bezeichnungen** — kein Belegbild,
kein Betrag, kein Zeitpunkt. Das ist der ganze Grund, warum diese Architektur
statt eines Vision-Modells pro Beleg gewählt wurde: es geht ``BADEJUNGE SCH.``
raus, nicht ein Foto mit Uhrzeit und Filiale.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol, runtime_checkable


class ClassifierError(RuntimeError):
    """Der Dienst war nicht erreichbar oder hat die Anfrage abgelehnt.

    Ausdrücklich getrennt von „das Modell wusste es nicht": ein leeres Ergebnis
    ist eine gültige Antwort, ein gescheiterter Aufruf ist keine. Beides in
    denselben Zähler laufen zu lassen macht aus einem Kontostand-Problem eine
    Meldung, die wie ein Modellurteil aussieht.
    """


@dataclass(frozen=True, slots=True)
class Classification:
    """Ein Klassifizierungsergebnis.

    ``category is None`` heißt „weiß ich nicht" und ist ein **gültiges**
    Ergebnis, kein Fehler. Es ist ausdrücklich erwünscht: eine erfundene
    Kategorie kostet mehr als eine fehlende, weil sie als Vorschlag auf der
    Prüfseite landet und weggeklickt werden muss.
    """

    raw_name: str
    category: str | None


@runtime_checkable
class Classifier(Protocol):
    """Vertrag für alle Klassifizierer."""

    name: str

    async def classify(
        self,
        names: Sequence[str],
        *,
        categories: Sequence[str],
        merchant: str | None = None,
    ) -> list[Classification]:
        """Ordnet Bezeichnungen Kategorien zu.

        ``categories`` ist die abgeschlossene Auswahl: ist sie nicht leer, darf
        nichts anderes zurückkommen. Ist sie leer (frisches Wörterbuch), darf
        frei benannt werden — sonst wäre der erste Beleg nicht klassifizierbar.

        Fällt der Dienst bei **einem Teil** der Stapel aus, kommen die übrigen
        Ergebnisse trotzdem zurück — eine gescheiterte Klassifizierung ist kein
        Datenverlust, die Bezeichnung bleibt schlicht unbekannt.

        Scheitert **jeder** Aufruf, ist ``ClassifierError`` zu werfen. Sonst
        sähe ein Ausfall des Dienstes für den Aufrufer genauso aus wie ein
        Modell, das sich bei jeder Bezeichnung nicht festlegen wollte.
        """
        ...


class NoopClassifier:
    """Platzhalter: tut nichts und sagt das auch.

    Aktiv, solange kein ``ANTHROPIC_API_KEY`` gesetzt ist. Der Endpunkt
    antwortet dann mit 503 statt stumm nichts zu tun.
    """

    name = "noop"

    async def classify(
        self,
        names: Sequence[str],
        *,
        categories: Sequence[str],
        merchant: str | None = None,
    ) -> list[Classification]:
        return []


def get_classifier() -> Classifier:
    """Einziger Ort, an dem der aktive Klassifizierer ausgewählt wird."""
    # Import hier und nicht oben: app.config zieht pydantic-settings, und diese
    # Datei ist der Vertrag.
    from app.config import get_settings

    settings = get_settings()
    if not settings.anthropic_api_key:
        return NoopClassifier()

    from app.llm.claude import ClaudeClassifier

    return ClaudeClassifier(
        api_key=settings.anthropic_api_key,
        model=settings.classify_model,
        batch_size=settings.classify_batch_size,
    )
