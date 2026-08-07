from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Index, Text, text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin
from app.db.uuid7 import uuid7

# Freitext in der DB, gleiche Begründung wie bei transactions.source: eine
# neue Herkunft soll kein ALTER TYPE brauchen.
ORIGIN_MANUAL = "manual"
ORIGIN_LLM = "llm"


class ProductAlias(TimestampMixin, Base):
    """Was eine Bon-Bezeichnung eigentlich ist.

    Nachschlagewerk, kein Archiv: hier steht die aktuelle Auffassung davon,
    dass ``BADEJUNGE SCH`` Käse ist. Der originale Belegtext bleibt davon
    unberührt in ``attachments.ocr_raw`` und ``line_items.name`` stehen, und
    Buchungen kopieren die Kategorie beim Bestätigen — deshalb gibt es
    bewusst **keine** Fremdschlüsselbeziehung von ``line_items`` hierher.
    Einen Alias zu löschen darf keine Buchung anfassen.
    """

    __tablename__ = "product_aliases"
    __table_args__ = (
        # Zwei partielle Indizes statt eines UniqueConstraint über beide
        # Spalten: NULL kollidiert in Postgres nicht mit sich selbst. Ein
        # gewöhnliches UNIQUE (merchant, raw_name) würde denselben globalen
        # Eintrag beliebig oft durchlassen — dieselbe Eigenschaft, die bei
        # transactions.external_id erwünscht ist, wäre hier ein Fehler.
        Index(
            "uq_product_aliases_merchant_raw_name",
            "merchant",
            "raw_name",
            unique=True,
            postgresql_where=text("merchant IS NOT NULL"),
        ),
        Index(
            "uq_product_aliases_raw_name",
            "raw_name",
            unique=True,
            postgresql_where=text("merchant IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid7)

    # NULL = gilt bei allen Händlern. Ein Wert wird nur gesetzt, wenn dieselbe
    # Abkürzung bei zwei Händlern wirklich Verschiedenes bedeutet.
    merchant: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Immer normalisiert — siehe app/services/aliases.py. Ein roher, nicht
    # normalisierter Wert hier würde nie wieder getroffen werden.
    raw_name: Mapped[str] = mapped_column(Text, nullable=False)

    # NOT NULL: im Wörterbuch stehen nur Einträge, die etwas behaupten.
    # "Gesehen, aber unklassifiziert" ergibt sich aus den Belegpositionen
    # ohne Treffer, nicht aus NULL-Zeilen hier.
    category: Mapped[str] = mapped_column(Text, nullable=False)

    # Woher der Eintrag kam, unabhängig davon, ob er abgesegnet ist.
    origin: Mapped[str] = mapped_column(Text, nullable=False, server_default=ORIGIN_MANUAL)

    # NULL = Vorschlag, noch nicht bestätigt. Getrennt von origin, damit
    # später unterscheidbar bleibt, was selbst getippt und was nur
    # abgenickt wurde.
    confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    @property
    def is_confirmed(self) -> bool:
        return self.confirmed_at is not None

    def __repr__(self) -> str:  # pragma: no cover - Debug-Hilfe
        scope = self.merchant or "*"
        return f"<ProductAlias {scope}/{self.raw_name!r} → {self.category!r}>"
