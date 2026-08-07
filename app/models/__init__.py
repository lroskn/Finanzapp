"""Alle Modelle an einer Stelle importieren.

Alembics ``env.py`` und ``Base.metadata`` sehen eine Tabelle nur, wenn ihr
Modul auch importiert wurde. Deshalb hängt hier alles drin.
"""

from app.db.base import Base
from app.models.attachment import Attachment
from app.models.line_item import LineItem
from app.models.product_alias import ProductAlias
from app.models.transaction import Transaction

__all__ = ["Base", "Attachment", "LineItem", "ProductAlias", "Transaction"]
