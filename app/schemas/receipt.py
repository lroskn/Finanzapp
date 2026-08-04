from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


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
