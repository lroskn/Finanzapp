from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import SessionDep
from app.models.product_alias import ORIGIN_MANUAL
from app.schemas.alias import (
    AliasCreate,
    AliasOut,
    LookupOut,
    LookupResponse,
    SuggestionOut,
)
from app.services import aliases as service

router = APIRouter(tags=["aliases"])


@router.get(
    "/aliases/lookup",
    response_model=LookupResponse,
    summary="Bezeichnungen im Wörterbuch nachschlagen",
    description=(
        "Exakter Treffer setzt die Kategorie; für alles ohne exakten Treffer "
        "kommen unscharfe Vorschläge über Trigram-Ähnlichkeit zurück. Mehrere "
        "`name`-Parameter sind erlaubt und werden in einer Abfrage aufgelöst."
    ),
)
async def lookup(
    session: SessionDep,
    name: Annotated[list[str], Query(description="Rohtext, wird serverseitig normalisiert")],
    merchant: Annotated[
        str | None,
        Query(description="Ohne Angabe greifen nur die globalen Einträge."),
    ] = None,
) -> LookupResponse:
    found = await service.lookup_many(session, name, merchant=merchant)

    return LookupResponse(
        results={
            key: LookupOut(
                key=result.key,
                exact=AliasOut.model_validate(result.exact) if result.exact else None,
                suggestions=[
                    SuggestionOut(alias=AliasOut.model_validate(s.alias), score=s.score)
                    for s in result.suggestions
                ],
            )
            for key, result in found.items()
        }
    )


@router.post(
    "/aliases",
    response_model=AliasOut,
    status_code=status.HTTP_201_CREATED,
    summary="Wörterbucheintrag anlegen oder bestätigen",
    description=(
        "Immer `origin='manual'` und bestätigt — über diesen Weg kommt nur "
        "Handarbeit herein. Ein bestehender Eintrag wird überschrieben, auch "
        "ein bereits bestätigter: du korrigierst dich selbst."
    ),
)
async def create_alias(payload: AliasCreate, session: SessionDep) -> AliasOut:
    try:
        alias = await service.upsert(
            session,
            payload.raw_name,
            payload.category,
            merchant=payload.merchant,
            origin=ORIGIN_MANUAL,
            confirmed=True,
        )
    except ValueError as exc:
        # Normalisiert bleibt nichts übrig ("...", "* *"). Das ist eine
        # Eingabe, die der Client so nicht schicken sollte.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    return AliasOut.model_validate(alias)
