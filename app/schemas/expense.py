from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import as_utc
from app.services.payment_methods import canonical as canonical_payment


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

    @field_validator("payment_method")
    @classmethod
    def _payment(cls, v: str) -> str:
        return canonical_payment(v) or v


class ExpenseUpdate(BaseModel):
    """Eine Korrektur an einer bestehenden Buchung.

    Alles ist optional, und **nicht mitgeschickt heißt unverändert** — der
    Service liest dafür ``model_fields_set``. Der Unterschied ist echt:
    ``category`` und ``note`` sollen sich ausdrücklich auf ``null`` setzen,
    also leeren lassen.

    Was hier **fehlt**, fehlt mit Absicht: ``user_id``, ``source``,
    ``external_id``, ``status`` und ``line_items``. Der Eigentümer steht
    gespiegelt in ``expense_shares.owner_id``, die Herkunft ist die Klammer
    gegen Doppelbuchungen, und die Elemente hängen an der Summenklammer — für
    jedes davon wäre ein Änderungsweg ein eigener Entwurf und nicht ein
    zusätzliches Feld.
    """

    model_config = ConfigDict(extra="forbid")

    booked_at: datetime | None = None
    merchant: str | None = Field(default=None, min_length=1)
    amount_cents: int | None = Field(
        default=None, description="Cent-Integer. Nur ohne Elemente und ohne Anteil änderbar."
    )
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    category: str | None = Field(default=None, description="null leert die Kategorie.")
    payment_method: str | None = Field(default=None, min_length=1)
    note: str | None = Field(default=None, description="null leert die Notiz.")

    @field_validator("booked_at")
    @classmethod
    def _to_utc(cls, v: datetime | None) -> datetime | None:
        return as_utc(v) if v is not None else None

    @field_validator("currency")
    @classmethod
    def _upper(cls, v: str | None) -> str | None:
        return v.upper() if v is not None else None

    @field_validator("booked_at", "merchant", "amount_cents", "currency", "payment_method")
    @classmethod
    def _not_clearable(cls, v: object) -> object:
        """Diese Felder lassen sich ändern, aber nicht leeren.

        Validatoren laufen in Pydantic v2 **nicht** auf Vorgabewerten. Ein
        weggelassenes Feld kommt hier also gar nicht an; nur ein ausdrücklich
        auf ``null`` gesetztes tut es, und genau das soll scheitern. Ohne diese
        Unterscheidung wäre „Feld nicht mitgeschickt" von „Feld auf null" nicht
        zu trennen, und eine Korrektur an der Notiz löschte den Händler mit.
        """
        if v is None:
            raise ValueError("darf nicht null sein — Feld weglassen heißt unverändert")
        return v

    @field_validator("payment_method")
    @classmethod
    def _payment(cls, v: str | None) -> str | None:
        """Deutsche Beschriftung → Schlüssel, alles andere unverändert.

        Läuft nach ``_not_clearable`` (Validatoren desselben Feldes gehen in
        Definitionsreihenfolge), sieht also nie ``None``. Der Rückweg steht
        hier und nicht im Service, weil er zur API-Grenze gehört — dieselbe
        Stelle, an der Euro zu Cent werden.
        """
        return canonical_payment(v)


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


class DeletePreviewOut(BaseModel):
    """Was ein Löschen entfernen würde. Die Zahl steht vor dem Klick auf dem Schirm.

    Dieselbe Bauart wie die Vorschau beim rückwirkenden Kündigen eines Abos:
    ein eigener Aufruf, der nichts ändert, und die Antwort ist genau das, was
    die Bestätigungsfrage aufzählt.
    """

    model_config = ConfigDict(from_attributes=True)

    blocked: str | None = Field(
        default=None,
        description="Warum nicht gelöscht werden darf: settled_share, subscription. "
        "null heißt löschbar.",
    )
    amount_cents: int
    currency: str
    merchant: str | None
    item_count: int
    share_labels: list[str] = Field(
        default_factory=list,
        description="Gegenparts, deren übernommene Zeile ersatzlos verschwindet.",
    )
    receipt_count: int = Field(
        description="Belege, die als ungebucht nach /pruefen zurückkehren. "
        "Gelöscht wird davon nichts."
    )
    receipt_images: int = Field(
        description="Davon die, deren Bild noch auf der Platte liegt."
    )
