"""Sammelt alle /api-Routen unter einer gemeinsamen Auth-Dependency.

Die Prüfung hängt am Router, nicht an den einzelnen Endpoints — so kann eine
neue Route nicht versehentlich ungeschützt hinzukommen.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api import aliases, expenses, receipts
from app.api.deps import require_token

api_router = APIRouter(prefix="/api", dependencies=[Depends(require_token)])
api_router.include_router(expenses.router)
api_router.include_router(receipts.router)
api_router.include_router(aliases.router)
