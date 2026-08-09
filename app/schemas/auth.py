"""Schemas rund um Anmeldung, eigenes Konto und geteilte Kosten."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.share import MODES


class LoginRequest(BaseModel):
    handle: str = Field(min_length=1, max_length=64, description="Anmeldename")
    password: str = Field(min_length=1, max_length=1024)


class LoginResponse(BaseModel):
    handle: str
    display_name: str | None
    public_id: str


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=8, max_length=1024)


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_agent: str | None
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    current: bool = False


class MeOut(BaseModel):
    """Was die Einstellungen anzeigen.

    Der API-Token steht hier im Klartext — das ist der Zweck des Endpunkts.
    Er hängt hinter derselben Auth wie alles andere; wer ihn abrufen kann,
    ist bereits angemeldet.
    """

    id: uuid.UUID
    handle: str
    display_name: str | None
    public_id: str
    api_token: str
    api_token_created_at: datetime
    has_password: bool


class TokenOut(BaseModel):
    api_token: str
    api_token_created_at: datetime


# --------------------------------------------------------------------------- #
# Teilen
# --------------------------------------------------------------------------- #


class ShareCreate(BaseModel):
    """Eine Buchung mit jemandem teilen.

    Entweder ``mode`` (die drei Knöpfe) **oder** ``amount_cents`` direkt.
    Gespeichert wird immer ein Cent-Betrag; der Modus rechnet ihn nur aus.
    """

    counterpart_public_id: str = Field(min_length=1, max_length=32)
    mode: str = Field(default="even", description=f"eines von {sorted(MODES)}")
    amount_cents: int | None = Field(
        default=None,
        description=(
            "Überschreibt die Berechnung aus dem Modus. Vorzeichenbehaftet aus "
            "Sicht des Buchungsbesitzers: positiv = der andere schuldet."
        ),
    )
    note: str | None = Field(default=None, max_length=500)


class ShareCounterpart(BaseModel):
    public_id: str
    label: str


class ShareOut(BaseModel):
    id: uuid.UUID
    transaction_id: uuid.UUID
    counterpart: ShareCounterpart
    # Aus Sicht des abfragenden Benutzers: positiv = bekommt Geld.
    amount_cents: int
    mode: str
    note: str | None
    settled_at: datetime | None
    created_at: datetime

    # Kontext der Buchung, damit die Liste ohne zweiten Lesepfad auskommt.
    merchant: str | None
    booked_at: datetime
    currency: str
    transaction_amount_cents: int
    is_owner: bool


class BalanceOut(BaseModel):
    """Saldo gegenüber einer Person. Positiv = die Person schuldet mir."""

    counterpart: ShareCounterpart
    net_cents: int
    currency: str
    open_count: int
    last_shared_at: datetime
