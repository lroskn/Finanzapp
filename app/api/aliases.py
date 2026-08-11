from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from app import i18n
from app.api.deps import CurrentLanguage, SessionDep
from app.llm.base import ClassifierError
from app.models.product_alias import ORIGIN_MANUAL
from app.schemas.alias import (
    AliasCreate,
    AliasOut,
    ClassifyRequest,
    ClassifyResponse,
    LookupOut,
    LookupResponse,
    SuggestionOut,
)
from app.services import aliases as service
from app.services import classify as classify_service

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
    "/aliases/classify",
    response_model=ClassifyResponse,
    summary="Unbekannte Bezeichnungen vom Sprachmodell einsortieren lassen",
    description=(
        "Schickt die Bezeichnungen, zu denen noch kein Wörterbucheintrag "
        "existiert, an das Sprachmodell und schreibt die Antworten als "
        "**Vorschläge** (`origin='llm'`, `confirmed_at=NULL`).\n\n"
        "Ein Vorschlag setzt keine Kategorie: `lookup_many()` gibt "
        "unbestätigte Einträge als Vorschlag zurück, nicht als exakten "
        "Treffer. Bestätigt wird auf der Prüfseite, mit einem Klick.\n\n"
        "Nach draußen gehen ausschließlich die Bezeichnungen und der "
        "Händlername — kein Bild, kein Betrag, kein Zeitpunkt."
    ),
    responses={
        502: {
            "description": "Das Sprachmodell hat abgelehnt oder war nicht erreichbar"
        },
        503: {"description": "Kein ANTHROPIC_API_KEY gesetzt, Klassifizierung abgeschaltet"},
    },
)
async def classify_aliases(
    payload: ClassifyRequest, session: SessionDep, lang: CurrentLanguage
) -> ClassifyResponse:
    try:
        report = await classify_service.classify_unknown(
            session, payload.names, merchant=payload.merchant
        )
    except classify_service.ClassifierUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=exc.localized(lang),
        ) from exc
    except ClassifierError as exc:
        # Getrennt von 503: „nicht konfiguriert" und „Aufruf gescheitert" sind
        # zwei verschiedene nächste Schritte. Die Meldung der API geht
        # unverändert mit — bei leerem Guthaben oder falschem Schlüssel steht
        # dort genau das, und sonst rät man auf der Prüfseite.
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=i18n.t("error.llm_unreachable", lang, detail=exc),
        ) from exc

    return ClassifyResponse(
        requested=report.requested,
        skipped=report.skipped,
        classified=report.classified,
        undecided=report.undecided,
        model=report.model,
        results=[AliasOut.model_validate(a) for a in report.written],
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
async def create_alias(
    payload: AliasCreate, session: SessionDep, lang: CurrentLanguage
) -> AliasOut:
    try:
        alias = await service.upsert(
            session,
            payload.raw_name,
            payload.category,
            merchant=payload.merchant,
            origin=ORIGIN_MANUAL,
            confirmed=True,
            lang=lang,
        )
    except ValueError as exc:
        # Normalisiert bleibt nichts übrig ("...", "* *"). Das ist eine
        # Eingabe, die der Client so nicht schicken sollte.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    return AliasOut.model_validate(alias)
