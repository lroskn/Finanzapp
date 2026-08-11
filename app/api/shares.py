"""Geteilte Kosten über die API.

Was hier **nicht** steht, ist so wichtig wie das, was hier steht: es gibt
keinen Endpunkt, der Benutzer auflistet, sucht oder vervollständigt. Der
einzige Weg zu einer fremden Person führt über ihre Benutzer-ID, und die
bekommt man von ihr selbst.

``GET /api/shares/counterparts`` sieht nach einer Ausnahme aus, ist aber
keine: es liefert nur Personen, mit denen der Aufrufer bereits geteilt hat.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response, status

from app import i18n
from app.api.deps import CurrentLanguage, CurrentUser, SessionDep
from app.models.share import ExpenseShare
from app.models.user import User
from app.schemas.auth import BalanceOut, ShareCounterpart, ShareCreate, ShareOut
from app.services import expenses as expense_service
from app.services import shares as share_service
from app.services import users as user_service

router = APIRouter(tags=["shares"])


def _counterpart_of(share: ExpenseShare, me: uuid.UUID) -> User:
    return share.counterpart if share.owner_id == me else share.owner


def _to_out(share: ExpenseShare, me: uuid.UUID) -> ShareOut:
    other = _counterpart_of(share, me)
    return ShareOut(
        id=share.id,
        transaction_id=share.transaction_id,
        counterpart=ShareCounterpart(public_id=other.public_id, label=other.label),
        # Immer aus Sicht des Abfragenden — der gespeicherte Wert steht aus
        # Sicht des Besitzers, und die Drehung gehört an genau eine Stelle.
        amount_cents=share.signed_for(me),
        mode=share.mode,
        note=share.note,
        settled_at=share.settled_at,
        created_at=share.created_at,
        merchant=share.transaction.merchant,
        booked_at=share.transaction.booked_at,
        currency=share.transaction.currency,
        transaction_amount_cents=share.transaction.amount_cents,
        is_owner=share.owner_id == me,
        item_count=len(share.items),
    )


@router.post(
    "/expenses/{transaction_id}/share",
    response_model=ShareOut,
    status_code=status.HTTP_201_CREATED,
    summary="Eine Buchung mit jemandem teilen",
)
async def share_expense(
    transaction_id: uuid.UUID,
    payload: ShareCreate,
    user: CurrentUser,
    session: SessionDep,
    lang: CurrentLanguage,
) -> ShareOut:
    transaction = await expense_service.find_owned(session, transaction_id, user.id)
    if transaction is None:
        # Fremd und nicht vorhanden sind von außen dasselbe.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=i18n.t("error.transaction_not_found", lang),
        )

    counterpart = await user_service.by_public_id(session, payload.counterpart_public_id)
    if counterpart is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=i18n.t("error.no_such_user", lang),
        )

    try:
        share = await share_service.create_share(
            session,
            transaction,
            counterpart,
            mode=payload.mode,
            amount_cents=payload.amount_cents,
            note=payload.note,
            line_item_ids=payload.line_item_ids,
        )
    except share_service.ShareError as exc:
        # Die Meldung in der Sprache des Aufrufers; str(exc) bleibt für das
        # Log deutsch, unabhängig davon, wer gerade angemeldet war.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=exc.localized(lang)
        ) from exc

    await session.refresh(share, ["transaction", "owner", "counterpart"])
    return _to_out(share, user.id)


@router.get("/shares", response_model=list[ShareOut], summary="Eigene Anteile")
async def list_shares(
    user: CurrentUser,
    session: SessionDep,
    settled: Annotated[
        bool | None, Query(description="true = beglichen, false = offen, weglassen = alles")
    ] = False,
    counterpart: Annotated[str | None, Query(description="Benutzer-ID des Gegenparts")] = None,
) -> list[ShareOut]:
    counterpart_id = None
    if counterpart:
        other = await user_service.by_public_id(session, counterpart)
        if other is None:
            return []
        counterpart_id = other.id

    rows = await share_service.list_for_user(
        session, user.id, settled=settled, counterpart_id=counterpart_id
    )
    return [_to_out(s, user.id) for s in rows]


@router.get("/shares/balances", response_model=list[BalanceOut], summary="Offene Salden")
async def list_balances(user: CurrentUser, session: SessionDep) -> list[BalanceOut]:
    return [
        BalanceOut(
            counterpart=ShareCounterpart(
                public_id=b.counterpart.public_id, label=b.counterpart.label
            ),
            net_cents=b.net_cents,
            currency=b.currency,
            open_count=b.open_count,
            last_shared_at=b.last_shared_at,
        )
        for b in await share_service.balances(session, user.id)
    ]


@router.get(
    "/shares/counterparts",
    response_model=list[ShareCounterpart],
    summary="Zuletzt geteilt mit",
)
async def list_counterparts(user: CurrentUser, session: SessionDep) -> list[ShareCounterpart]:
    """Die „Zuletzt"-Liste im Teilen-Dialog.

    Keine Benutzersuche: hier stehen ausschließlich Personen, mit denen der
    Aufrufer schon einmal bewusst geteilt hat.
    """
    return [
        ShareCounterpart(public_id=u.public_id, label=u.label)
        for u in await share_service.recent_counterparts(session, user.id)
    ]


@router.post("/shares/{share_id}/settle", response_model=ShareOut, summary="Als beglichen markieren")
async def settle_share(
    share_id: uuid.UUID,
    user: CurrentUser,
    session: SessionDep,
    lang: CurrentLanguage,
    settled: Annotated[bool, Query(description="false nimmt die Markierung zurück")] = True,
) -> ShareOut:
    share = await share_service.find_for_user(session, share_id, user.id)
    if share is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=i18n.t("error.share_not_found", lang),
        )

    await share_service.settle(session, share, user, settled=settled)
    return _to_out(share, user.id)


@router.delete(
    "/shares/{share_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Teilung zurücknehmen",
)
async def delete_share(
    share_id: uuid.UUID,
    user: CurrentUser,
    session: SessionDep,
    lang: CurrentLanguage,
    response: Response,
) -> Response:
    """Nur der Besitzer der Buchung darf eine Teilung ganz entfernen.

    Der Gegenpart kann sie als beglichen markieren, aber nicht löschen — sonst
    verschwände eine offene Forderung auf Wunsch des Schuldners.
    """
    share = await share_service.find_for_user(session, share_id, user.id)
    if share is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=i18n.t("error.share_not_found", lang),
        )
    if share.owner_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=i18n.t("error.only_owner_may_revoke", lang),
        )

    await share_service.delete_share(session, share)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response
