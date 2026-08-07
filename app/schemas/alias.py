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


class AliasCreate(BaseModel):
    raw_name: str = Field(min_length=1, description="Rohtext; wird serverseitig normalisiert.")
    category: str = Field(min_length=1)
    merchant: str | None = Field(
        default=None,
        description="Leer lassen heißt 'gilt bei allen Händlern'. Nur setzen, wenn "
        "dieselbe Abkürzung bei zwei Händlern Verschiedenes bedeutet.",
    )
