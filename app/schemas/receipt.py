from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import as_utc
from app.schemas.expense import LineItemIn


class AttachmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    transaction_id: uuid.UUID | None
    file_path: str | None
    file_deleted_at: datetime | None
    sha256: str
    mime_type: str | None
    ocr_status: str
    ocr_model: str | None
    created_at: datetime
    duplicate: bool = Field(
        default=False,
        description="True, wenn dieser sha256 bereits vorlag und kein neuer "
        "Datensatz angelegt wurde.",
    )


class ReceiptUploadResponse(BaseModel):
    attachments: list[AttachmentOut]


class ReceiptBookingCreate(BaseModel):
    """Was die Prüfseite abschickt, wenn du einen Beleg bestätigst.

    Kein ``Idempotency-Key`` nötig: der sha256 des Belegbildes ist der
    Schlüssel, und den kennt der Server schon.
    """

    booked_at: datetime | None = Field(
        default=None,
        description="Zeitpunkt vom Beleg. Fehlt er, wird jetzt (UTC) eingesetzt.",
    )
    merchant: str = Field(min_length=1)
    amount_cents: int = Field(
        description="Die gedruckte Belegsumme in Cent. Negativ = Ausgabe. "
        "Sind Positionen angegeben, müssen sie sich exakt hierauf summieren."
    )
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
