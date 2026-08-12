"""Zahlarten als Schlüssel statt als deutsche Beschriftung

Revision ID: 0009
Revises: 0008
Create Date: 2026-08-12

``transactions.payment_method`` und ``subscriptions.payment_method`` trugen bis
hierher das, was im Formular stand: „Bargeld", „Überweisung". Damit war der
Wert an eine Sprache gebunden, und auf einer spanischen Oberfläche stand in der
Buchungsliste weiter „Lastschrift".

Ab hier steht dort ein Schlüssel (``cash``, ``transfer``), und das Etikett
kommt aus dem Katalog — Begründung in ``app/services/payment_methods.py``.

Drei Dinge zur Bauart:

* **Nur die sechs bekannten Werte wandern.** Die Spalte ist und bleibt
  Freitext; was über die API hereinkam, hat niemand vorgegeben und wird
  deshalb auch nicht umgeschrieben. Die Anzeige reicht Unbekanntes roh durch.
* **Kein ``server_default``, kein CHECK, kein Enum.** Dieselbe Regel wie bei
  den Statuswerten und bei ``users.language``: die Menge ändert sich noch, und
  eine Migration auf einem Enum ist unangenehm.
* **``downgrade`` ist echt.** Der Rückweg ist eindeutig, weil die Abbildung in
  beide Richtungen eindeutig ist — bis auf ``ueberweisung`` ohne Umlaut, das
  es in der Oberfläche nie gab und das beim Zurück auf „Überweisung" landet.
"""

from __future__ import annotations

from typing import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("transactions", "subscriptions")

# Beschriftung → Schlüssel. Hält bewusst eine eigene Kopie statt
# ``payment_methods.LEGACY_LABELS`` zu importieren: eine Migration beschreibt
# einen Stand der Vergangenheit und darf sich nicht ändern, wenn jemand später
# eine siebte Zahlart ergänzt.
FORWARD: dict[str, str] = {
    "Bargeld": "cash",
    "Kreditkarte": "credit_card",
    "PayPal": "paypal",
    "Überweisung": "transfer",
    "Lastschrift": "direct_debit",
}

# ``girocard`` fehlt in beiden Richtungen mit Absicht: der Wert ist schon der
# Schlüssel, ein UPDATE darauf wäre eine Zeile ohne Wirkung.
BACKWARD: dict[str, str] = {key: label for label, key in FORWARD.items()}


def _rewrite(mapping: dict[str, str]) -> None:
    """Der Vergleich läuft über ``lower()``, und zwar aus einem echten Fund.

    In der Bestandsdatenbank stand neben „Kreditkarte" aus dem Formular auch
    ein von Hand über die API geschriebenes „kreditkarte". Exakt verglichen
    bliebe das stehen und stünde ab hier als einziger roher Wert zwischen
    lauter übersetzten — und ``payment_methods.canonical()`` faltet beim
    Schreiben ohnehin schon die Groß-/Kleinschreibung.
    """
    for table in TABLES:
        for old, new in mapping.items():
            op.execute(
                sa.text(
                    f"UPDATE {table} SET payment_method = :new WHERE lower(payment_method) = :old"
                ).bindparams(new=new, old=old.lower())
            )


def upgrade() -> None:
    _rewrite(FORWARD)


def downgrade() -> None:
    _rewrite(BACKWARD)
