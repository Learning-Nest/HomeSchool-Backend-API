"""Billing: what a family's access is, verifying a Google Play purchase, and Google's notifications."""

from __future__ import annotations

import base64
import binascii
import json
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select

from app import ratelimit
from app.config import get_settings
from app.deps import WRITE_ROLES, DbSession, ParentActor, membership
from app.errors import ApiError, not_found
from app.models import FamilyMembership
from app.schemas import BillingStatusOut, PlayPushIn, PlayVerifyIn
from app.services import billing, entitlements, play

router = APIRouter(prefix="/v1", tags=["billing"])
_push_bearer = HTTPBearer(auto_error=False, scheme_name="PubSubPush")


def _family(db, actor, family_id: uuid.UUID | None) -> uuid.UUID:
    if family_id is None:
        family_id = db.scalar(
            select(FamilyMembership.family_id)
            .where(FamilyMembership.user_id == actor.user_id, FamilyMembership.role.in_(WRITE_ROLES))
            .limit(1)
        )
        if family_id is None:
            raise not_found()
    membership(db, actor, family_id, WRITE_ROLES)
    return family_id


def _status(db, family_id: uuid.UUID) -> BillingStatusOut:
    s = get_settings()
    access = entitlements.access_for(db, family_id)
    return BillingStatusOut(
        family_id=family_id,
        enforced=s.billing_enforced,
        state=access.state,
        can_use=not s.billing_enforced or access.can_use,
        access_ends_at=access.ends_at,
        grace_ends_at=access.grace_ends_at,
        trial_eligible=entitlements.trial_eligible(db, family_id),
        trial_days=s.billing_trial_days,
        product_id=s.play_product_id,
        base_plan_id=entitlements.running_base_plan(db, family_id),
        max_children=s.billing_max_children,
    )


@router.get("/billing/subscription", response_model=BillingStatusOut)
def subscription(actor: ParentActor, db: DbSession, family_id: uuid.UUID | None = None) -> BillingStatusOut:
    """The family's access state. Owners and guardians only."""
    return _status(db, _family(db, actor, family_id))


@router.post("/billing/play/verify", response_model=BillingStatusOut)
def verify(body: PlayVerifyIn, actor: ParentActor, db: DbSession) -> BillingStatusOut:
    """The app sends a purchase token after buying or restoring. The server checks it with Google and acknowledges it."""
    family_id = _family(db, actor, body.family_id)
    ratelimit.check(f"play-verify:{actor.user_id}", 30, 3600)
    billing.verify_purchase(db, family_id, body.purchase_token)
    return _status(db, family_id)


@router.post("/webhooks/play-rtdn", status_code=204)
def play_notification(
    body: PlayPushIn,
    db: DbSession,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_push_bearer)],
) -> Response:
    """Google Play real-time developer notifications, pushed by Pub/Sub with a signed token."""
    if creds is None:
        raise ApiError(401, "unauthenticated")
    play.verify_push_token(creds.credentials)
    try:
        data = json.loads(base64.b64decode(body.message.data, validate=True))
    except (binascii.Error, ValueError):
        return Response(status_code=204)  # unreadable: redelivering it would not help
    if isinstance(data, dict):
        billing.apply_notification(db, data)
    return Response(status_code=204)
