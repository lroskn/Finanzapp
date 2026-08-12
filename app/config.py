"""Konfiguration ausschließlich aus der Umgebung — siehe .env.example."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = Field(
        default="postgresql+asyncpg://finance:finance@db:5432/finance",
        description="SQLAlchemy-DSN, Treiber muss asyncpg sein.",
    )
    api_token: str = Field(
        default="",
        description="Bearer-Token für /api/*. Leer = alle API-Requests werden abgelehnt.",
    )
    data_dir: Path = Field(
        default=Path("/data"),
        description="Wurzel für Nutzdaten; Belege liegen darunter in receipts/.",
    )
    log_level: str = Field(default="INFO")
    receipt_keep_count: int = Field(
        default=10,
        ge=1,
        description="Anzahl Belegbilder, die auf der Platte bleiben.",
    )
    ocr_url: str = Field(
        default="",
        description=(
            "Basis-URL des OCR-Service, z. B. http://ocr:8080. "
            "Leer = NoopOCR, jeder Upload landet auf 'skipped'."
        ),
    )
    ocr_timeout_s: float = Field(
        default=120.0,
        gt=0,
        description=(
            "Zeitgrenze für einen OCR-Aufruf. Großzügig: ein Beleg braucht "
            "gemessen ~2,4 s, mit Drehungs-Rückfallebene das Vierfache."
        ),
    )

    anthropic_api_key: str = Field(
        default="",
        description=(
            "Schlüssel für die Claude-API (Wörterbuch-Klassifizierung). "
            "Leer = NoopClassifier, der Endpunkt antwortet mit 503 und alles "
            "andere läuft unverändert weiter."
        ),
    )
    classify_model: str = Field(
        default="claude-haiku-4-5",
        description=(
            "Modell für die Klassifizierung. Haiku reicht für kurze "
            "Textzuordnung; ein Fehlgriff landet ohnehin nur als unbestätigter "
            "Vorschlag."
        ),
    )
    classify_batch_size: int = Field(
        default=50,
        ge=1,
        le=200,
        description=(
            "Bezeichnungen pro API-Aufruf. Größer heißt: der Systemprompt "
            "amortisiert sich über mehr Positionen."
        ),
    )

    @field_validator("database_url")
    @classmethod
    def _require_async_driver(cls, v: str) -> str:
        # Ein synchroner DSN würde erst tief im ersten Request knallen, mit einer
        # Fehlermeldung die nicht nach "falscher Treiber" aussieht. Lieber hier.
        if "+asyncpg" not in v:
            raise ValueError(
                "DATABASE_URL muss den asyncpg-Treiber verwenden: "
                "postgresql+asyncpg://user:pass@host:5432/db"
            )
        return v

    @field_validator("log_level")
    @classmethod
    def _normalise_log_level(cls, v: str) -> str:
        level = v.strip().upper()
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if level not in allowed:
            raise ValueError(f"LOG_LEVEL muss einer von {sorted(allowed)} sein, nicht {v!r}")
        return level

    @property
    def receipts_dir(self) -> Path:
        return self.data_dir / "receipts"

    @property
    def subscription_icons_dir(self) -> Path:
        return self.data_dir / "subscriptions"


@lru_cache
def get_settings() -> Settings:
    """Gecached, damit die Env genau einmal gelesen wird.

    In Tests mit ``get_settings.cache_clear()`` zurücksetzen.
    """
    return Settings()
