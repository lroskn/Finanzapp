"""Das Kategorienvokabular eines Benutzers.

Bis August 2026 war die Startliste eine Konstante im Code
(``categories.BASE_CATEGORIES``) und die ``datalist`` zeigte zusätzlich jede
Kategorie, die **irgendwer** schon einmal vergeben hatte. Beides war falsch,
und zwar aus zwei verschiedenen Gründen:

* Die Liste über alle Benutzer war eine vergessene ``WHERE user_id``-Klausel.
  Kein Betrag und kein Händler standen darin, aber sehr wohl die Auskunft,
  welche Fächer die anderen Konten auf diesem Host führen.
* Eine deutsche Startliste ist auf einer spanischen Oberfläche eine Einladung,
  dasselbe Fach ein zweites Mal unter anderem Namen anzulegen. Kategorien
  werden **nicht** übersetzt (CLAUDE.md, „Übersetzt wird die Oberfläche, nicht
  die Daten") — also darf die App auch keine vorgeben, die eine Sprache
  behauptet, die der Benutzer nicht spricht.

Deshalb steht das Vokabular jetzt als Daten hier, je Benutzer. Migration 0010
hat den Bestand einmalig geseedet; **neue Konten fangen leer an** und tippen
ihre Fächer in ihrer Sprache selbst.

**Das ist keine Kategorienverwaltung.** Es gibt keine Oberfläche dafür, keinen
Endpunkt und keine Möglichkeit, einen Eintrag umzubenennen — das steht
weiterhin unter „Bewusst nicht gebaut". Die Tabelle ist ausschließlich der
Startbestand: was ein Mensch tippt, kommt über seine Buchungen dazu, so wie
vorher auch. Der Unterschied ist nur, dass der Anfang jetzt jemandem gehört.

Und deshalb **kein Fremdschlüssel auf ``transactions.category``**: die Spalte
dort bleibt Freitext und eine Kopie, kein Verweis. Einen Eintrag hier zu
löschen darf keine Buchung anfassen — dieselbe Regel wie zwischen Wörterbuch
und ``line_items``.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.db.uuid7 import uuid7

if TYPE_CHECKING:
    from app.models.user import User


class UserCategory(TimestampMixin, Base):
    __tablename__ = "user_categories"
    __table_args__ = (
        # Zweimal dasselbe Fach beim selben Benutzer wäre eine doppelte Zeile
        # in der datalist. Über Benutzergrenzen hinweg ist derselbe Name
        # dagegen ausdrücklich erlaubt — er bedeutet dort etwas anderes und
        # geht niemanden sonst etwas an.
        UniqueConstraint("user_id", "name", name="uq_user_categories_user_name"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid7)

    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )

    # Freitext wie in ``transactions.category``, und mit Absicht dieselbe
    # Gestalt: die datalist vereinigt beide Quellen, und ein normalisierter
    # Eintrag hier stünde neben seiner rohen Fassung von dort.
    name: Mapped[str] = mapped_column(Text, nullable=False)

    user: Mapped["User"] = relationship()
