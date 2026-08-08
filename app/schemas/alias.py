from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class AliasOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    merchant: str | None
    raw_name: str
    category: str
    origin: str
    confirmed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class SuggestionOut(BaseModel):
    alias: AliasOut
    score: float = Field(description="Trigram-Ähnlichkeit, 0..1.")


class LookupOut(BaseModel):
    key: str = Field(description="Der normalisierte Name, unter dem gesucht wurde.")
    exact: AliasOut | None = Field(
        default=None, description="Exakter Treffer. Setzt die Kategorie."
    )
    suggestions: list[SuggestionOut] = Field(
        default_factory=list,
        description="Unscharfe Treffer. Ausdrücklich Vorschläge — sie setzen "
        "nichts, sie warten auf eine Bestätigung.",
    )


class LookupResponse(BaseModel):
    # Schlüssel ist der normalisierte Name, nicht der eingereichte Rohtext.
    results: dict[str, LookupOut]


class ClassifyRequest(BaseModel):
    """Was die Prüfseite abschickt, wenn sie unbekannte Positionen einsortieren lässt."""

    names: list[str] = Field(
        min_length=1,
        max_length=500,
        description="Rohtexte vom Beleg. Bereits bekannte werden serverseitig übersprungen.",
    )
    merchant: str | None = Field(
        default=None,
        description="Hilft dem Modell — dieselbe Abkürzung bedeutet bei zwei "
        "Händlern Verschiedenes. Es geht dabei nur der Name der Kette hinaus, "
        "keine Filiale und kein Zeitpunkt.",
    )


class ClassifyResponse(BaseModel):
    requested: int = Field(description="Bezeichnungen nach Normalisierung und Entdopplung.")
    skipped: int = Field(description="Standen bereits im Wörterbuch, bestätigt oder nicht.")
    classified: int = Field(description="Neue Vorschläge, geschrieben mit confirmed_at=NULL.")
    undecided: int = Field(description="Das Modell wollte sich nicht festlegen.")
    model: str | None = None
    results: list[AliasOut] = Field(
        default_factory=list,
        description="Die geschriebenen Vorschläge. Sie lösen bewusst **nicht** "
        "auf — bis jemand sie bestätigt, erscheinen sie auf der Prüfseite als "
        "anklickbarer Vorschlag, nicht als gesetzte Kategorie.",
    )


class AliasCreate(BaseModel):
    raw_name: str = Field(min_length=1, description="Rohtext; wird serverseitig normalisiert.")
    category: str = Field(min_length=1)
    merchant: str | None = Field(
        default=None,
        description="Leer lassen heißt 'gilt bei allen Händlern'. Nur setzen, wenn "
        "dieselbe Abkürzung bei zwei Händlern Verschiedenes bedeutet.",
    )
