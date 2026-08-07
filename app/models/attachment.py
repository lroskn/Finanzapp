from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import DateTime, ForeignKey, Index, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, utcnow
from app.db.uuid7 import uuid7

if TYPE_CHECKING:
    from app.models.transaction import Transaction

OCR_PENDING = "pending"
OCR_DONE = "done"
OCR_SKIPPED = "skipped"
OCR_NEEDS_REVIEW = "needs_review"
OCR_FAILED = "failed"


class Attachment(Base):
    __tablename__ = "attachments"
    __table_args__ = (
        # Deckt die Retention-Abfrage ab: nach Status filtern, nach Alter
        # sortieren. Steht seit Migration 0001 in der DB und muss hier
        # mitdeklariert sein — sonst hält --autogenerate ihn für überflüssig
        # und schreibt ein op.drop_index() in die nächste Migration.
        Index("ix_attachments_ocr_status_created_at", "ocr_status", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid7)

    # Nullable: ein Beleg kann hochgeladen werden, bevor die Buchung existiert.
    # Die Zuordnung passiert später (per OCR oder manuell).
    transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("transactions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # NULL, sobald die Retention die Datei von der Platte geräumt hat.
    # Die Zeile bleibt dann trotzdem bestehen — ocr_raw und sha256 sind
    # dauerhaft, nur das Bild ist wegwerfbar.
    file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    file_deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    sha256: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    mime_type: Mapped[str | None] = mapped_column(Text, nullable=True)

    ocr_raw: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    ocr_model: Mapped[str | None] = mapped_column(Text, nullable=True)
    ocr_status: Mapped[str] = mapped_column(Text, nullable=False, server_default=OCR_PENDING)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        server_default=func.now(),
    )

    transaction: Mapped["Transaction | None"] = relationship(back_populates="attachments")

    @property
    def file_present(self) -> bool:
        return self.file_path is not None

    def __repr__(self) -> str:  # pragma: no cover - Debug-Hilfe
        return f"<Attachment {self.id} {self.ocr_status} {self.sha256[:12]}…>"
