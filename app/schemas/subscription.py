"""Schemas für Abos.

Zwei Dinge werden hier und nur hier geprüft, weil die DB sie bewusst nicht
prüft:

* **Rhythmus und Modus** sind Textspalten (dieselbe Regel wie bei den
  Statuswerten — ein vierter Wert soll keine Migration kosten). Die gültigen
  Werte stehen in Python, und die Grenze, an der jemand von außen etwas
  hineinreicht, ist dieses Modul.
* **Gegenpart und Modus gehören zusammen.** Ein CHECK dafür würde die Löschung
  eines Benutzers scheitern lassen (Begründung am Modell), also steht die
  Paarung hier.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.share import MODES
from app.models.subscription import UNITS
from app.services.payment_methods import canonical as canonical_payment


class SubscriptionBase(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    merchant: str | None = Field(
        default=None,
        max_length=200,
        description="Was als Händler in die Buchung wandert. Leer heißt: der Name.",
    )
    category: str | None = Field(default=None, max_length=200)
    payment_method: str | None = Field(default=None, max_length=100)
    note: str | None = Field(default=None, max_length=500)

    amount_cents: int = Field(description="Cent-Integer. Negativ = Ausgabe, positiv = Einnahme.")
    currency: str = Field(default="EUR", min_length=3, max_length=3)

    interval_unit: str = Field(description=f"eines von {sorted(UNITS)}")
    interval_count: int = Field(default=1, ge=1, le=365)
    anchor_day: int | None = Field(
        default=None,
        ge=1,
        le=31,
        description="Tag im Monat. Leer heißt: der Tag aus starts_on. Der 31. "
        "wird in kurzen Monaten auf den letzten Tag geklemmt.",
    )
    anchor_month: int | None = Field(
        default=None, ge=1, le=12, description="Nur bei interval_unit='year'."
    )

    starts_on: date
    ends_on: date | None = Field(
        default=None, description="Letzte Fälligkeit, inklusive. Leer heißt: läuft weiter."
    )
    active: bool = True

    share_counterpart_public_id: str | None = Field(default=None, max_length=32)
    share_mode: str | None = Field(default=None, description=f"eines von {sorted(MODES)}")

    @field_validator("payment_method")
    @classmethod
    def _payment(cls, v: str | None) -> str | None:
        """Deutsche Beschriftung → Schlüssel. Siehe ``ExpenseCreate``.

        Ein Abo trägt seine Zahlart in jede erzeugte Buchung
        (``subscriptions.py:_build_transaction``), also muss sie hier dieselbe
        Gestalt haben wie dort — sonst steht in der Liste je nach Herkunft der
        Zeile einmal der Schlüssel und einmal die Beschriftung.
        """
        return canonical_payment(v)

    @model_validator(mode="after")
    def _check(self) -> "SubscriptionBase":
        if self.amount_cents == 0:
            raise ValueError("amount_cents darf nicht 0 sein")
        if self.interval_unit not in UNITS:
            raise ValueError(f"interval_unit muss eines von {sorted(UNITS)} sein")
        if self.share_mode is not None and self.share_mode not in MODES:
            raise ValueError(f"share_mode muss eines von {sorted(MODES)} sein")
        # Beides oder keins — ein Gegenpart ohne Rechenvorschrift ließe die
        # erste Fälligkeit auflaufen, nicht das Anlegen.
        if (self.share_counterpart_public_id is None) != (self.share_mode is None):
            raise ValueError("share_counterpart_public_id und share_mode nur gemeinsam")
        if self.ends_on is not None and self.ends_on < self.starts_on:
            raise ValueError("ends_on darf nicht vor starts_on liegen")
        return self


class SubscriptionCreate(SubscriptionBase):
    pass


class SubscriptionUpdate(SubscriptionBase):
    """Vollständiges Ersetzen, kein PATCH.

    Ein Abo hat wenige Felder, und ein Teil-Update über einen Rhythmus ist die
    Sorte Halbwissen, bei der am Ende ``anchor_day`` zu einem ``interval_unit``
    steht, das es nicht mehr gibt.
    """


class SubscriptionCounterpart(BaseModel):
    # from_attributes auch hier: ohne das scheitert die Übernahme des
    # verschachtelten ``User`` aus dem Modell, obwohl das äußere Schema es
    # kann — die Einstellung vererbt sich nicht.
    model_config = ConfigDict(from_attributes=True)

    public_id: str
    label: str


class SubscriptionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    merchant: str | None
    category: str | None
    payment_method: str | None
    note: str | None
    amount_cents: int
    currency: str
    interval_unit: str
    interval_count: int
    anchor_day: int | None
    anchor_month: int | None
    starts_on: date
    ends_on: date | None
    active: bool
    share_counterpart: SubscriptionCounterpart | None = None
    share_mode: str | None
    icon_path: str | None
    icon_source: str | None
    created_at: datetime
    updated_at: datetime

    # Abgeleitet, nicht gespeichert: der nächste Termin und wie viele
    # Fälligkeiten offen sind. Beides rechnet der Service bei jedem Aufruf neu.
    next_due: date | None = None
    open_count: int = 0


class SubscriptionPreview(BaseModel):
    """Was ein Abo mit diesen Angaben bis heute erzeugen würde.

    Der Schutz gegen „Startdatum 2019 kippt 80 Buchungen in die Liste": die
    Zahl steht vor dem Speichern auf dem Schirm.
    """

    count: int
    first: date | None = None
    last: date | None = None
    total_cents: int


class EndPreviewItem(BaseModel):
    transaction_id: uuid.UUID
    booked_at: datetime
    due_on: date
    amount_cents: int
    blocked_reason: str | None = None


class EndPreviewOut(BaseModel):
    ends_on: date
    removable: list[EndPreviewItem] = Field(default_factory=list)
    blocked: list[EndPreviewItem] = Field(default_factory=list)
    removable_cents: int = 0


class IconFetch(BaseModel):
    """Die Domain, bei der das Logo geholt werden soll.

    Was ein Mensch tippt, darf hier ankommen: ``https://netflix.com/de/``
    genauso wie ``netflix.com``. Zurechtgeschnitten wird in
    ``subscription_icons.normalize_domain``.
    """

    domain: str = Field(min_length=3, max_length=253)


class EndApply(BaseModel):
    ends_on: date
    keep_transaction_ids: list[uuid.UUID] = Field(
        default_factory=list,
        description="Diese Buchungen stehenlassen — für den Fall, dass die "
        "Abbuchung wirklich stattgefunden hat.",
    )
