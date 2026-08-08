from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.alias import SuggestionOut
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


class ReceiptLineOut(BaseModel):
    """Eine vorgeschlagene Position, samt Wörterbuch-Auflösung."""

    raw_name: str = Field(description="Der Text vom Beleg, unverändert wie gedruckt.")
    total_cents: int = Field(
        description="Der **gedruckte** Betrag, immer positiv. Nicht die signierte "
        "Buchungssumme — die entsteht erst aus `credit`."
    )
    credit: bool = Field(
        description="Vorschlag für das Gutschrift-Häkchen. Kommt aus einem "
        "gedruckten Minus oder daraus, dass die Positionen sonst nicht auf die "
        "Endsumme aufgehen. Bleibt eine Entscheidung des Menschen."
    )
    qty: Decimal | None = None
    unit_price_cents: int | None = None
    position: int

    name_conf: float = Field(
        default=1.0,
        description="Schlechteste Wortkonfidenz in `raw_name` (0–1). Minimum, "
        "nicht Mittelwert — gefragt ist, ob **ein** Wort verlesen sein könnte.",
    )
    name_uncertain: bool = Field(
        default=False,
        description="`name_conf` liegt unter der gemessenen Schwelle "
        "(`receipt_lines.NAME_CONF_THRESHOLD`). Die Prüfseite markiert das Feld "
        "rot. Heißt „hier war sich die Engine unsicher\", **nicht** „hier steht "
        "etwas Falsches\" — und ein fehlendes Kennzeichen ist keine Zusicherung, "
        "dass gut gelesen wurde.",
    )

    category: str | None = Field(
        default=None,
        description="Kategorie aus einem **exakten** Wörterbuchtreffer. Unscharfe "
        "Treffer setzen sie nicht, die stehen in `suggestions`.",
    )
    suggestions: list[SuggestionOut] = Field(default_factory=list)


class ReceiptLinesResponse(BaseModel):
    """Was die Prüfseite braucht, um die Tabelle vorzubefüllen.

    Wird bei jedem Aufruf frisch aus ``ocr_raw`` gerechnet und nirgends
    gespeichert: ``ocr_raw`` bleibt dauerhaft, die Ableitung ist damit immer
    reproduzierbar — und ein gespeichertes Ergebnis wäre ein Zwischenzustand,
    der in Listen und Summen nichts verloren hat.
    """

    attachment_id: uuid.UUID
    ocr_status: str
    parsed: bool = Field(
        description="False heißt: es gibt kein lesbares `ocr_raw` (kein OCR "
        "gelaufen oder ein älteres Rohformat). Kein Fehler — die App läuft "
        "auch ganz ohne OCR-Dienst."
    )
    merchant: str | None = Field(
        default=None, description="Aus dem Bon-Kopf geraten. Vorbelegung, kein Fakt."
    )
    total_cents: int | None = Field(
        default=None, description="Die gedruckte Endsumme, positiv."
    )
    total_confident: bool = Field(
        default=False,
        description="True, wenn die Positionen exakt auf `total_cents` aufgehen.",
    )
    slope_deg: float = Field(
        default=0.0, description="Erkannte Schräglage des Bons in Grad. Diagnose."
    )
    lines: list[ReceiptLineOut] = Field(default_factory=list)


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
