"""Alle Modelle an einer Stelle importieren.

Alembics ``env.py`` und ``Base.metadata`` sehen eine Tabelle nur, wenn ihr
Modul auch importiert wurde. Deshalb hängt hier alles drin.
"""

from app.db.base import Base
from app.models.attachment import Attachment
from app.models.line_item import LineItem
from app.models.product_alias import ProductAlias
from app.models.share import ExpenseShare, ExpenseShareItem
from app.models.subscription import Subscription
from app.models.transaction import Transaction
from app.models.user import User, UserSession
from app.models.user_category import UserCategory

__all__ = [
    "Base",
    "Attachment",
    "ExpenseShare",
    "ExpenseShareItem",
    "LineItem",
    "ProductAlias",
    "Subscription",
    "Transaction",
    "User",
    "UserCategory",
    "UserSession",
]
