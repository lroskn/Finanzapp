"""Sammelt alle /api-Routen unter einer gemeinsamen Auth-Dependency.

Die Prüfung hängt am Router, nicht an den einzelnen Endpoints — so kann eine
neue Route nicht versehentlich ungeschützt hinzukommen. Anmelden und Abmelden
stehen deshalb an einem **eigenen** Router daneben statt als Ausnahme in der
Dependency: eine Ausnahmeliste wächst mit der Zeit, ein zweiter Router nicht.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api import aliases, auth, expenses, me, receipts, shares, subscriptions
from app.api.deps import current_user

api_router = APIRouter(prefix="/api")

# Offen — hier meldet man sich ja gerade erst an.
api_router.include_router(auth.router)

_protected = APIRouter(dependencies=[Depends(current_user)])
_protected.include_router(expenses.router)
_protected.include_router(receipts.router)
_protected.include_router(aliases.router)
_protected.include_router(me.router)
_protected.include_router(shares.router)
_protected.include_router(subscriptions.router)

api_router.include_router(_protected)
