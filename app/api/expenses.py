from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Header, Query, Response, status

from app.api.deps import CurrentUser, SessionDep
from app.schemas.common import Page, as_utc
from app.schemas.expense import ExpenseCreate, ExpenseOut
from app.services import expenses as service

router = APIRouter(tags=["expenses"])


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
