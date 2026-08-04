from __future__ import annotations

from datetime import datetime, timezone
from typing import Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    """Offset-Paginierung. ``total`` ist die Gesamtzahl vor limit/offset."""

    items: list[T]
    total: int = Field(description="Treffer insgesamt, ohne limit/offset")
    limit: int
    offset: int


def as_utc(value: datetime) -> datetime:
    """Naive Zeitstempel werden als UTC gelesen, aware wird nach UTC konvertiert.

    Ein naives Datum durchzureichen wäre die schlimmste Variante: es sähe
    korrekt aus und wäre je nach Serverzeitzone um Stunden daneben.
    """
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
