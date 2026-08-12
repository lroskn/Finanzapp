"""Abos über die API.

Die Endpunkte fallen in drei Gruppen:

* **Verwalten** — anlegen, ändern, löschen. Löschen entfernt die *Regel*, nie
  die daraus entstandenen Buchungen; die haben stattgefunden.
* **Vorschau** — was würde dieses Abo erzeugen (``/preview``), und was würde
  ein Enddatum wieder entfernen (``/end/preview``). Beide antworten, ohne
  etwas zu tun. Sie sind der Grund, warum die Automatik vertretbar ist: die
  Zahl steht vor dem Klick auf dem Schirm.
* **Nachholen** — der Lauf, der offene Fälligkeiten bucht. Läuft im Betrieb
  als BackgroundTask nach jedem Seitenaufruf; hier steht er zusätzlich als
  Endpunkt, damit ein Shortcut ihn anstoßen kann und damit Tests ihn ohne
  Umweg über eine HTML-Seite auslösen können.

Wie überall gilt: eine fremde Ressource ist **404**, nicht 403 — eine 403
bestätigte, dass es sie gibt.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, Query, Response, UploadFile, status

from app import i18n
from app.api.deps import CurrentLanguage, CurrentUser, SessionDep, SettingsDep
from app.models.subscription import Subscription
from app.schemas.subscription import (
    EndApply,
    EndPreviewItem,
    EndPreviewOut,
    IconFetch,
    SubscriptionCreate,
    SubscriptionOut,
    SubscriptionPreview,
    SubscriptionUpdate,
)
from app.services import subscription_icons as icon_service
from app.services import subscriptions as service
from app.services import users as user_service

router = APIRouter(tags=["subscriptions"])


def _to_out(
    sub: Subscription, *, next_due: object = None, open_count: int = 0
) -> SubscriptionOut:
    out = SubscriptionOut.model_validate(sub)
    out.next_due = next_due
    out.open_count = open_count
    return out


async def _fields_from(
    payload: SubscriptionCreate | SubscriptionUpdate,
    session: SessionDep,
    user: CurrentUser,
    lang: str,
) -> dict:
    """Das Schema in Modellfelder übersetzen — inklusive Gegenpart-Auflösung.

    Die Benutzer-ID wird hier zum ersten und einzigen Mal aufgelöst. Es gibt
    weiterhin keinen Endpunkt, der Benutzer auflistet: wer teilen will, hat
    die ID vom Gegenüber bekommen.
    """
    fields = payload.model_dump(exclude={"share_counterpart_public_id"})

    counterpart_id = None
    if payload.share_counterpart_public_id is not None:
        counterpart = await user_service.by_public_id(
            session, payload.share_counterpart_public_id
        )
        if counterpart is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=i18n.t("error.no_such_user", lang),
            )
        if counterpart.id == user.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=i18n.t("error.share_self", lang),
            )
        counterpart_id = counterpart.id

    fields["share_counterpart_id"] = counterpart_id
    return fields


async def _owned_or_404(
    session: SessionDep, subscription_id: uuid.UUID, user: CurrentUser, lang: str
) -> Subscription:
    sub = await service.find_owned(session, subscription_id, user.id)
    if sub is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=i18n.t("error.subscription_not_found", lang),
        )
    return sub


@router.get("/subscriptions", response_model=list[SubscriptionOut], summary="Abos auflisten")
async def list_subscriptions(
    session: SessionDep,
    user: CurrentUser,
    include_inactive: Annotated[bool, Query()] = True,
) -> list[SubscriptionOut]:
    subs = await service.list_for_user(session, user.id, include_inactive=include_inactive)
    offen = await service.open_counts(session, user.id, subs, tz_name=user.timezone)
    return [
        _to_out(
            sub,
            next_due=service.next_due_for(sub, tz_name=user.timezone),
            open_count=offen.get(sub.id, 0),
        )
        for sub in subs
    ]


@router.post(
    "/subscriptions",
    response_model=SubscriptionOut,
    status_code=status.HTTP_201_CREATED,
    summary="Abo anlegen",
)
async def create_subscription(
    payload: SubscriptionCreate,
    session: SessionDep,
    user: CurrentUser,
    lang: CurrentLanguage,
) -> SubscriptionOut:
    fields = await _fields_from(payload, session, user, lang)
    sub = await service.create(session, user.id, **fields)
    return _to_out(sub, next_due=service.next_due_for(sub, tz_name=user.timezone))


@router.post(
    "/subscriptions/preview",
    response_model=SubscriptionPreview,
    summary="Was dieses Abo bis heute erzeugen würde",
)
async def preview_subscription(
    payload: SubscriptionCreate, user: CurrentUser
) -> SubscriptionPreview:
    """Antwortet, ohne etwas zu speichern.

    Steht bewusst **vor** dem Anlegen zur Verfügung: ein Startdatum in der
    fernen Vergangenheit erzeugt beim ersten Nachhol-Lauf entsprechend viele
    Buchungen, und das soll niemanden überraschen.
    """
    tage = service.preview_dates(payload, tz_name=user.timezone)
    return SubscriptionPreview(
        count=len(tage),
        first=tage[0] if tage else None,
        last=tage[-1] if tage else None,
        total_cents=len(tage) * payload.amount_cents,
    )


@router.get(
    "/subscriptions/{subscription_id}", response_model=SubscriptionOut, summary="Ein Abo"
)
async def get_subscription(
    subscription_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
    lang: CurrentLanguage,
) -> SubscriptionOut:
    sub = await _owned_or_404(session, subscription_id, user, lang)
    offen = await service.open_counts(session, user.id, [sub], tz_name=user.timezone)
    return _to_out(
        sub,
        next_due=service.next_due_for(sub, tz_name=user.timezone),
        open_count=offen.get(sub.id, 0),
    )


@router.put(
    "/subscriptions/{subscription_id}", response_model=SubscriptionOut, summary="Abo ändern"
)
async def update_subscription(
    subscription_id: uuid.UUID,
    payload: SubscriptionUpdate,
    session: SessionDep,
    user: CurrentUser,
    lang: CurrentLanguage,
) -> SubscriptionOut:
    """Ändert die Regel — wirksam ab der nächsten Fälligkeit.

    Bereits erzeugte Buchungen bleiben stehen, auch bei einer Preisänderung.
    Sie sind abgeschlossene Datensätze und zugleich die Preishistorie.
    """
    sub = await _owned_or_404(session, subscription_id, user, lang)
    fields = await _fields_from(payload, session, user, lang)
    sub = await service.update(session, sub, **fields)
    return _to_out(sub, next_due=service.next_due_for(sub, tz_name=user.timezone))


@router.delete(
    "/subscriptions/{subscription_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Abo löschen (Buchungen bleiben)",
)
async def delete_subscription(
    subscription_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
    lang: CurrentLanguage,
) -> None:
    sub = await _owned_or_404(session, subscription_id, user, lang)
    await service.delete(session, sub)


# --------------------------------------------------------------------------
# Kündigen
# --------------------------------------------------------------------------


def _plan_to_out(plan: service.EndPlan) -> EndPreviewOut:
    def item(transaction, reason: str | None) -> EndPreviewItem:
        parsed = service.parse_external_id(transaction.external_id or "")
        return EndPreviewItem(
            transaction_id=transaction.id,
            booked_at=transaction.booked_at,
            due_on=parsed[1] if parsed else transaction.booked_at.date(),
            amount_cents=transaction.amount_cents,
            blocked_reason=reason,
        )

    return EndPreviewOut(
        ends_on=plan.ends_on,
        removable=[item(t, None) for t in plan.removable],
        blocked=[item(t, reason) for t, reason in plan.blocked],
        removable_cents=plan.removable_cents,
    )


@router.post(
    "/subscriptions/{subscription_id}/end/preview",
    response_model=EndPreviewOut,
    summary="Was ein Enddatum entfernen würde",
)
async def preview_end(
    subscription_id: uuid.UUID,
    payload: EndApply,
    session: SessionDep,
    user: CurrentUser,
    lang: CurrentLanguage,
) -> EndPreviewOut:
    """Ändert nichts. Zeigt, welche Buchungen wegfielen und welche bleiben müssen.

    Blockiert bleibt, woran ein Mensch gearbeitet hat: ein ausgeglichener
    Anteil (es ist echtes Geld geflossen) und ein angehängter Beleg.
    """
    sub = await _owned_or_404(session, subscription_id, user, lang)
    plan = await service.plan_end(session, sub, payload.ends_on)
    return _plan_to_out(plan)


@router.post(
    "/subscriptions/{subscription_id}/end",
    response_model=EndPreviewOut,
    summary="Abo beenden, auch rückwirkend",
)
async def end_subscription(
    subscription_id: uuid.UUID,
    payload: EndApply,
    session: SessionDep,
    user: CurrentUser,
    lang: CurrentLanguage,
) -> EndPreviewOut:
    sub = await _owned_or_404(session, subscription_id, user, lang)
    try:
        plan = await service.apply_end(
            session, sub, payload.ends_on, keep_ids=set(payload.keep_transaction_ids)
        )
    except service.SubscriptionError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=exc.localized(lang)
        ) from exc

    # Was tatsächlich entfernt wurde: alles Entfernbare außer dem, was
    # ausdrücklich stehenbleiben sollte.
    behalten = set(payload.keep_transaction_ids)
    plan = service.EndPlan(
        ends_on=plan.ends_on,
        removable=[t for t in plan.removable if t.id not in behalten],
        blocked=plan.blocked,
    )
    return _plan_to_out(plan)


# --------------------------------------------------------------------------
# Icon
# --------------------------------------------------------------------------


@router.post(
    "/subscriptions/{subscription_id}/icon/fetch",
    response_model=SubscriptionOut,
    summary="Favicon beim Dienst selbst holen",
)
async def fetch_icon(
    subscription_id: uuid.UUID,
    payload: IconFetch,
    session: SessionDep,
    user: CurrentUser,
    settings: SettingsDep,
    lang: CurrentLanguage,
) -> SubscriptionOut:
    """Holt das Icon **einmalig** und legt es lokal ab.

    Danach braucht die Anwendung dafür kein Netz mehr. Bewusst direkt beim
    Dienst und nicht über einen Favicon-Dienst Dritter — der bekäme sonst
    Stück für Stück mitgeteilt, welche Abos hier laufen.
    """
    sub = await _owned_or_404(session, subscription_id, user, lang)
    try:
        icon = await icon_service.fetch(payload.domain)
    except icon_service.IconError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=i18n.t(exc.key, lang, **exc.params),
        ) from exc

    icon_service.store(settings, sub, icon, source=icon_service.normalize_domain(payload.domain))
    await session.commit()
    await session.refresh(sub)
    return _to_out(sub, next_due=service.next_due_for(sub, tz_name=user.timezone))


@router.post(
    "/subscriptions/{subscription_id}/icon",
    response_model=SubscriptionOut,
    summary="Icon selbst hochladen",
)
async def upload_icon(
    subscription_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
    settings: SettingsDep,
    lang: CurrentLanguage,
    file: Annotated[UploadFile, File(description="PNG, JPEG, GIF oder ICO")],
) -> SubscriptionOut:
    """Die Korrektur für alles, was der automatische Abruf danebengreift."""
    sub = await _owned_or_404(session, subscription_id, user, lang)

    data = await file.read()
    if len(data) > icon_service.MAX_ICON_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=i18n.t("error.icon_too_large", lang, limit=icon_service.MAX_ICON_BYTES // 1024),
        )

    # Am Inhalt erkannt, nicht am mitgeschickten Content-Type: der kommt vom
    # Browser und sagt nichts darüber, was in der Datei steht.
    icon = icon_service.sniff(data)
    if icon is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=i18n.t("error.icon_not_an_image", lang),
        )

    icon_service.store(settings, sub, icon, source=icon_service.SOURCE_UPLOAD)
    await session.commit()
    await session.refresh(sub)
    return _to_out(sub, next_due=service.next_due_for(sub, tz_name=user.timezone))


@router.get(
    "/subscriptions/{subscription_id}/icon",
    summary="Icon ausliefern",
    response_class=Response,
    responses={404: {"description": "Kein Icon, oder das Abo gehört jemand anderem"}},
)
async def get_icon(
    subscription_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
    lang: CurrentLanguage,
) -> Response:
    sub = await _owned_or_404(session, subscription_id, user, lang)
    if not sub.icon_path or not Path(sub.icon_path).is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=i18n.t("error.icon_missing", lang),
        )

    return Response(
        content=Path(sub.icon_path).read_bytes(),
        media_type=icon_service.content_type_of(sub),
        headers={
            # Die Datei stammt von einem fremden Server. ``nosniff`` verhindert,
            # dass der Browser sie trotz unseres Content-Type als etwas anderes
            # interpretiert.
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=86400",
        },
    )


@router.delete(
    "/subscriptions/{subscription_id}/icon",
    response_model=SubscriptionOut,
    summary="Icon entfernen (zurück zur Buchstabenkachel)",
)
async def delete_icon(
    subscription_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
    settings: SettingsDep,
    lang: CurrentLanguage,
) -> SubscriptionOut:
    sub = await _owned_or_404(session, subscription_id, user, lang)
    icon_service.clear(settings, sub)
    await session.commit()
    await session.refresh(sub)
    return _to_out(sub, next_due=service.next_due_for(sub, tz_name=user.timezone))


# --------------------------------------------------------------------------
# Nachholen
# --------------------------------------------------------------------------


@router.post(
    "/subscriptions/catch-up",
    response_model=list[uuid.UUID],
    summary="Offene Fälligkeiten jetzt buchen",
)
async def catch_up_now(session: SessionDep, user: CurrentUser) -> list[uuid.UUID]:
    """Bucht, was offen ist, und gibt die neuen Buchungs-IDs zurück.

    Idempotent: ein zweiter Aufruf liefert eine leere Liste. Im Betrieb läuft
    derselbe Code nach jedem Seitenaufruf im Hintergrund — dieser Endpunkt ist
    für alles ohne Browser.
    """
    erzeugt = await service.catch_up(session, user.id, tz_name=user.timezone)
    return [t.id for t in erzeugt]
