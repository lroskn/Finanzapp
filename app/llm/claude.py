"""Klassifizierer über die Claude-API.

Warum Haiku 4.5 (`claude-haiku-4-5`): kurze Textklassifikation ist sein
Zuschnitt, und die Kostenfrage entscheidet hier ohnehin nichts — über die
Lebensdauer dieser App geht es um einen zweistelligen Cent-Betrag, egal welches
Modell. Ausschlaggebend ist, dass ein Fehlgriff billig ist: der Eintrag landet
als ``origin='llm'``, ``confirmed_at=NULL`` und kostet einen Klick, keine
falschen Daten.

Drei Entscheidungen, die hier festhängen:

* **Ein Aufruf für viele Bezeichnungen.** Der Systemprompt amortisiert sich
  über ``batch_size`` Positionen statt über eine — das ist der Faktor, nicht
  die Modellwahl.
* **Structured Outputs statt Parsen.** ``output_config.format`` mit
  JSON-Schema garantiert eine auswertbare Antwort; keine Regex, keine
  Wiederholschleife. Die Kategorien stehen als ``enum`` im Schema und begrenzen
  damit die Ausgabe auf das bestehende Vokabular.
* **Kein Prompt-Caching.** Die Mindestlänge für einen cachebaren Prefix ist
  modellabhängig und liegt bei Haiku 4.5 mit 4096 Token am höchsten; dieser
  Systemprompt ist ein Bruchteil davon. Ein ``cache_control`` hier täte
  stillschweigend nichts und kostete beim Wachsen den Schreibaufschlag.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from typing import Any

from app.llm.base import Classification

log = logging.getLogger(__name__)

# Ohne Denken: die Aufgabe ist eine Zuordnung pro Zeile, kein mehrstufiges
# Schlussfolgern. Auf Haiku 4.5 gibt es adaptives Denken ohnehin nicht.
MAX_TOKENS = 4096

SYSTEM_PROMPT = """\
Du ordnest Artikelbezeichnungen von deutschen Kassenbons Warenkategorien zu.

Die Bezeichnungen kommen aus einer OCR-Erkennung von Thermopapier. Sie sind
abgekürzt, in Großbuchstaben, oft verstümmelt, und Umlaute sind gefaltet
(MUESLI für MÜSLI). Verlesene Zeichen sind normal: "BADEJUNCE SCH" ist
"BADEJUNGE SCH.", ein Weichkäse.

Regeln:
- Ordne jeder Bezeichnung genau eine Kategorie aus der vorgegebenen Liste zu.
- Bist du dir nicht sicher, gib null zurück. Das ist die richtige Antwort und
  kein Fehler. Eine falsche Kategorie kostet mehr als eine fehlende.
- Rate nicht anhand von Bruchstücken. "TEEK." ist nur dann Tee, wenn der Rest
  der Bezeichnung dazu passt.
- Antworte für jede Bezeichnung genau einmal, in der Reihenfolge der Eingabe,
  und gib die Bezeichnung unverändert zurück.\
"""


class ClaudeClassifier:
    """Ordnet Bon-Bezeichnungen über die Claude-API Kategorien zu."""

    name = "claude"

    def __init__(self, *, api_key: str, model: str, batch_size: int = 50) -> None:
        self.api_key = api_key
        self.model = model
        self.batch_size = batch_size

    async def classify(
        self,
        names: Sequence[str],
        *,
        categories: Sequence[str],
        merchant: str | None = None,
    ) -> list[Classification]:
        if not names:
            return []

        # Import hier: ohne gesetzten API-Key wird diese Klasse nie gebaut, und
        # dann soll auch das SDK nicht geladen werden müssen.
        from anthropic import AsyncAnthropic

        client = AsyncAnthropic(api_key=self.api_key)
        out: list[Classification] = []

        for start in range(0, len(names), self.batch_size):
            chunk = list(names[start : start + self.batch_size])
            try:
                out.extend(await self._classify_chunk(client, chunk, categories, merchant))
            except Exception:
                # Ein Ausfall darf nichts kaputt machen: die Bezeichnungen
                # dieses Stapels bleiben schlicht unbekannt, so wie vorher.
                log.exception("Klassifizierung von %d Bezeichnungen fehlgeschlagen", len(chunk))

        return out

    async def _classify_chunk(
        self,
        client: Any,
        names: list[str],
        categories: Sequence[str],
        merchant: str | None,
    ) -> list[Classification]:
        response = await client.messages.create(
            model=self.model,
            max_tokens=MAX_TOKENS,
            system=SYSTEM_PROMPT,
            output_config={"format": {"type": "json_schema", "schema": _schema(categories)}},
            messages=[{"role": "user", "content": _user_message(names, categories, merchant)}],
        )

        if response.stop_reason == "refusal":
            log.warning("Klassifizierung abgelehnt: %s", response.stop_details)
            return []

        # output_config.format garantiert einen Textblock mit gültigem JSON.
        text = next((b.text for b in response.content if b.type == "text"), "")
        if not text:
            log.warning("Leere Antwort (stop_reason=%s)", response.stop_reason)
            return []

        payload = json.loads(text)
        allowed = set(categories)
        results: list[Classification] = []
        for item in payload.get("items", []):
            raw_name = str(item.get("raw_name", "")).strip()
            category = item.get("category")
            if not raw_name:
                continue
            # Gegenprüfung trotz enum im Schema: das Vokabular ist die eine
            # Zusage, auf die sich der Rest der App verlässt.
            if category is not None and allowed and category not in allowed:
                log.warning("Kategorie %r nicht im Vokabular, verworfen", category)
                category = None
            results.append(Classification(raw_name=raw_name, category=category))

        log.info(
            "Klassifiziert: %d von %d Bezeichnungen (%d Token rein, %d raus)",
            sum(1 for r in results if r.category),
            len(names),
            response.usage.input_tokens,
            response.usage.output_tokens,
        )
        return results


def _schema(categories: Sequence[str]) -> dict[str, Any]:
    """JSON-Schema für die Antwort.

    Die Kategorien stehen als ``enum`` drin und sind damit die einzige
    zulässige Ausgabe — das verhindert wuchernde Beinahe-Duplikate ("Käse",
    "Käseprodukte", "Milchprodukte/Käse"). Neue Kategorien legt weiterhin ein
    Mensch an, indem er auf der Prüfseite etwas Neues tippt.

    Bei leerer Liste (frisches Wörterbuch) fällt die Beschränkung weg, sonst
    wäre der allererste Beleg nicht klassifizierbar.
    """
    if categories:
        category_schema: dict[str, Any] = {
            "anyOf": [
                {"type": "string", "enum": list(categories)},
                {"type": "null"},
            ]
        }
    else:
        category_schema = {"type": ["string", "null"]}

    return {
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "raw_name": {"type": "string"},
                        "category": category_schema,
                    },
                    "required": ["raw_name", "category"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["items"],
        "additionalProperties": False,
    }


def _user_message(names: list[str], categories: Sequence[str], merchant: str | None) -> str:
    parts: list[str] = []
    if merchant:
        # Der Händler ist ein echter Hinweis: dieselbe Abkürzung bedeutet bei
        # Rossmann etwas anderes als bei REWE. Es geht dabei nur der Name der
        # Kette raus, keine Filiale und kein Zeitpunkt.
        parts.append(f"Händler: {merchant}")
    if categories:
        parts.append("Erlaubte Kategorien:\n" + "\n".join(f"- {c}" for c in categories))
    else:
        parts.append(
            "Es gibt noch keine Kategorien. Vergib kurze, allgemeine deutsche "
            "Warenkategorien im Singular (z. B. Käse, Obst, Getränke)."
        )
    parts.append("Bezeichnungen:\n" + "\n".join(names))
    return "\n\n".join(parts)
