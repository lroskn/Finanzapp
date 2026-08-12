from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Query, Response, status

from app import i18n
from app.api.deps import CurrentLanguage, CurrentUser, SessionDep
from app.schemas.common import Page, as_utc
from app.schemas.expense import (
    DeletePreviewOut,
    ExpenseCreate,
    ExpenseOut,
    ExpenseUpdate,
)
from app.services import expenses as service

router = APIRouter(tags=["expenses"])


async def _owned_or_404(
    session: SessionDep, transaction_id: uuid.UUID, user_id: uuid.UUID, lang: str
):
    """Die eigene Buchung, sonst 404.

    Fremd und nicht vorhanden sind von außen dasselbe — eine 403 bestätigte,
    dass es die ID woanders gibt. Dieselbe Regel wie bei Belegen und Anteilen.
    """
    transaction = await service.find_owned(session, transaction_id, user_id)
    if transaction is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=i18n.t("error.transaction_not_found", lang),
        )
    return transaction


@router.post(
    "/expenses",
    response_model=ExpenseOut,
    status_code=status.HTTP_201_CREATED,
    summary="Buchung anlegen",
    responses={200: {"description": "Idempotency-Key war bereits bekannt, bestehende Buchung"}},
)
async def create_expense(
    payload: ExpenseCreate,
    session: SessionDep,
    user: CurrentUser,
    response: Response,
    idempotency_key: Annotated[
        str | None,
        Header(
            alias="Idempotency-Key",
            description="Wird als external_id mit source='manual' abgelegt. "
            "Bei Wiederholung kommt die bestehende Buchung mit 200 zurück.",
        ),
    ] = None,
) -> ExpenseOut:
    transaction, created = await service.create_expense(
        session, payload, user_id=user.id, idempotency_key=idempotency_key
    )
    # 201 nur beim tatsächlichen Anlegen; die Wiederholung ist ein Treffer, keine Neuanlage.
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return ExpenseOut.model_validate(transaction)


@router.get(
    "/expenses",
    response_model=Page[ExpenseOut],
    summary="Buchungen auflisten",
)
async def list_expenses(
    session: SessionDep,
    user: CurrentUser,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    source: Annotated[str | None, Query()] = None,
    date_from: Annotated[
        datetime | None, Query(alias="from", description="booked_at >= (inklusiv)")
    ] = None,
    date_to: Annotated[
        datetime | None, Query(alias="to", description="booked_at <= (inklusiv)")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[ExpenseOut]:
    items, total = await service.list_expenses(
        session,
        user.id,
        status=status_filter,
        source=source,
        date_from=as_utc(date_from) if date_from else None,
        date_to=as_utc(date_to) if date_to else None,
        limit=limit,
        offset=offset,
    )
    return Page[ExpenseOut](
        items=[ExpenseOut.model_validate(t) for t in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.patch(
    "/expenses/{transaction_id}",
    response_model=ExpenseOut,
    summary="Buchung korrigieren",
    responses={409: {"description": "Eine der Bremsen greift — siehe Meldung"}},
)
async def update_expense(
    transaction_id: uuid.UUID,
    payload: ExpenseUpdate,
    session: SessionDep,
    user: CurrentUser,
    lang: CurrentLanguage,
) -> ExpenseOut:
    """Ändert die mitgeschickten Felder. Weggelassen heißt unverändert.

    Geändert werden darf die Beschriftung der Buchung — Datum, Händler,
    Kategorie, Zahlart, Notiz. Betrag und Währung nur, solange weder Elemente
    noch ein Anteil daran hängen; ein ausgeglichener Anteil sperrt alles. Die
    Begründungen stehen an den Bremsen selbst in ``app/services/expenses.py``.
    """
    transaction = await _owned_or_404(session, transaction_id, user.id, lang)
    try:
        transaction = await service.update_expense(session, transaction, payload)
    except service.EditError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=exc.localized(lang)
        ) from exc
    return ExpenseOut.model_validate(transaction)


@router.post(
    "/expenses/{transaction_id}/delete/preview",
    response_model=DeletePreviewOut,
    summary="Was ein Löschen entfernen würde",
)
async def preview_delete(
    transaction_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
    lang: CurrentLanguage,
) -> DeletePreviewOut:
    """Ändert nichts. Dieselbe Bauart wie ``POST /subscriptions/{id}/end/preview``.

    POST und nicht GET, weil die Vorschau in dieser App schon einmal so
    aussieht und zwei Formen derselben Sache niemandem helfen.
    """
    transaction = await _owned_or_404(session, transaction_id, user.id, lang)
    return DeletePreviewOut.model_validate(service.plan_delete(transaction))


@router.delete(
    "/expenses/{transaction_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Buchung löschen",
    responses={409: {"description": "Ausgeglichener Anteil oder Abo-Buchung"}},
)
async def delete_expense(
    transaction_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
    lang: CurrentLanguage,
    response: Response,
) -> Response:
    """Löscht die Buchung samt Elementen und Anteilen.

    Belege gehen **nicht** mit: sie kehren als ungebucht nach ``/pruefen``
    zurück. Eine Abo-Buchung lässt sich nicht löschen — sie käme beim nächsten
    Seitenaufruf wieder, weil offene Fälligkeiten abgeleitet werden. Dafür gibt
    es ``ends_on`` am Abo.
    """
    transaction = await _owned_or_404(session, transaction_id, user.id, lang)
    try:
        await service.delete_expense(session, transaction)
    except service.EditError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=exc.localized(lang)
        ) from exc
    response.status_code = status.HTTP_204_NO_CONTENT
    return response
