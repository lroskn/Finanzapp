from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import as_utc


class LineItemIn(BaseModel):
    name: str | None = None
    category: str | None = Field(
        default=None,
        description="Kopie aus dem Wörterbuch, kein Verweis. Später dort zu "
        "korrigieren ändert diese Buchung absichtlich nicht.",
    )
    qty: Decimal | None = Field(default=None, max_digits=10, decimal_places=3)
    unit_price_cents: int | None = Field(default=None, description="Stückpreis in Cent")
    total_cents: int | None = Field(
        default=None,
        description="Positionssumme in Cent. Fehlt sie, wird sie aus qty × unit_price_cents "
        "kaufmännisch gerundet berechnet.",
    )
    position: int | None = None


class LineItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str | None
    category: str | None
    qty: Decimal | None
    unit_price_cents: int | None
    total_cents: int | None
    position: int | None


class ExpenseCreate(BaseModel):
    booked_at: datetime | None = Field(
        default=None, description="Fehlt der Wert, wird jetzt (UTC) eingesetzt."
    )
    merchant: str = Field(min_length=1)
    amount_cents: int = Field(description="Cent-Integer. Negativ = Ausgabe.")
    currency: str = Field(default="EUR", min_length=3, max_length=3)
    category: str | None = None
    payment_method: str = Field(min_length=1)
    note: str | None = None
    line_items: list[LineItemIn] = Field(default_factory=list)

    @field_validator("booked_at")
    @classmethod
    def _to_utc(cls, v: datetime | None) -> datetime | None:
        return as_utc(v) if v is not None else None

    @field_validator("currency")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.upper()


class ExpenseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    booked_at: datetime
    merchant: str | None
    amount_cents: int
    currency: str
    category: str | None
    payment_method: str | None
    note: str | None
    source: str
    external_id: str | None
    status: str
    created_at: datetime
    updated_at: datetime
    line_items: list[LineItemOut] = Field(default_factory=list)
