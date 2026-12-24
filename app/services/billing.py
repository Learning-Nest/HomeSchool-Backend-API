"""Recording Google Play purchases, reminders, the existing-family grant and periodic re-checks.

Google is the source of truth: a purchase token from the app or a notification is only ever used to ASK Google.
"""

from __future__ import annotations

import logging
import math
import uuid
from datetime import datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_factory
from app.errors import ApiError
from app.models import BillingReminder, Family, FamilyAccess, FamilyMembership, Subscription, User
from app.security import now
from app.services import email as email_service
from app.services import entitlements, play
from app.services.events import audit, emit

log = logging.getLogger("app.billing")

REMINDER_DAYS = (7, 1)


def _time(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def _status(state: str | None) -> str:
    if state == "SUBSCRIPTION_STATE_PENDING":
        return "pending"
    if state == "SUBSCRIPTION_STATE_PENDING_PURCHASE_CANCELED":
        return "revoked"
    return "active"  # whether it still gives access is decided by the expiry time


def account_of(info: dict) -> str | None:
    """The family id the app attached to the purchase."""
    return (info.get("externalAccountIdentifiers") or {}).get("obfuscatedExternalAccountId")


def record(db: Session, family_id: uuid.UUID, token: str, info: dict, *, client) -> Subscription:
    """Stores what Google says about `token` for `family_id`, then acknowledges it. Safe to repeat."""
    s = get_settings()
    lines = [li for li in info.get("lineItems", []) if li.get("productId") == s.play_product_id]
    if not lines:
        raise ApiError(422, "purchase_invalid")
    line = max(lines, key=lambda li: li.get("expiryTime") or "")
    owner = account_of(info)
    if owner is not None and owner != str(family_id):
        raise ApiError(422, "purchase_invalid", "This purchase belongs to another account.")

    # The app and Google's notification often arrive together: take turns, so the second one updates the first's row.
    db.execute(text("select pg_advisory_xact_lock(hashtext(:t))"), {"t": token})
    row = db.scalar(select(Subscription).where(Subscription.purchase_token == token).with_for_update())
    if row is not None and row.family_id != family_id:
        raise ApiError(422, "purchase_invalid", "This purchase belongs to another account.")
    status = _status(info.get("subscriptionState"))
    previous = None
    linked = info.get("linkedPurchaseToken")
    if linked:
        previous = db.scalar(
            select(Subscription).where(Subscription.purchase_token == linked, Subscription.family_id == family_id)
        )
    if row is None:
        row = Subscription(family_id=family_id, purchase_token=token, product_id=s.play_product_id, status=status)
        # Free days still left are added to the paid time; a top-up carries over what the earlier purchase had.
        if previous is not None and previous.status == "active":
            row.bonus_seconds = previous.bonus_seconds
        else:
            free = entitlements.free_period(db, family_id)
            row.bonus_seconds = max(0, int((free[1] - now()).total_seconds())) if free else 0
        db.add(row)
        audit(db, "billing.purchase_recorded", family_id=family_id, entity="family", entity_id=family_id)
        emit(db, "subscription.changed", {"family_id": family_id, "status": status}, aggregate_id=family_id)
    if row.status != "revoked" and row.status != "superseded":  # a refunded purchase never comes back to life
        row.status = status
    row.base_plan_id = (line.get("offerDetails") or {}).get("basePlanId")
    row.order_id = line.get("latestSuccessfulOrderId") or info.get("latestOrderId")
    row.current_period_end = _time(line.get("expiryTime"))
    row.test_purchase = "testPurchase" in info
    row.updated_at = now()
    if previous is not None and row.status == "active":
        previous.status, previous.updated_at = "superseded", now()
    if info.get("acknowledgementState") == "ACKNOWLEDGEMENT_STATE_ACKNOWLEDGED":
        row.acknowledged = True
    db.flush()
    if row.status == "active" and not row.acknowledged:
        # Google refunds a purchase that is not acknowledged within 3 days; the scheduled job retries failures.
        try:
            client.acknowledge(s.play_product_id, token)
            row.acknowledged = True
        except ApiError:
            log.error("acknowledge failed for subscription %s; will retry", row.id)
    return row


def verify_purchase(db: Session, family_id: uuid.UUID, token: str) -> Subscription:
    client = play.get_client()
    return record(db, family_id, token, client.get_subscription(token), client=client)


def apply_notification(db: Session, data: dict) -> None:
    """One decoded real-time developer notification. Runs without a signed-in user."""
    s = get_settings()
    if data.get("packageName") != s.play_package_name:
        return
    entitlements.use_billing_service(db)
    voided = data.get("voidedPurchaseNotification")
    if voided:
        row = db.scalar(select(Subscription).where(Subscription.purchase_token == voided.get("purchaseToken")))
        if row is not None and row.status != "revoked":
            row.status, row.updated_at = "revoked", now()
            audit(db, "billing.purchase_revoked", family_id=row.family_id, entity="family", entity_id=row.family_id)
            emit(db, "subscription.changed", {"family_id": row.family_id, "status": "revoked"})
        return
    token = (data.get("subscriptionNotification") or {}).get("purchaseToken")
    if not token:
        return  # test notification or something we do not sell
    client = play.get_client()
    try:
        info = client.get_subscription(token)
    except ApiError as exc:
        if exc.code == "purchase_invalid":
            return
        raise  # 503: Pub/Sub delivers it again
    known = db.scalar(
        select(Subscription)
        .where(Subscription.purchase_token.in_([token, info.get("linkedPurchaseToken") or token]))
        .limit(1)
    )
    family_id = known.family_id if known else None
    if family_id is None:
        try:
            family_id = uuid.UUID(account_of(info) or "")
        except ValueError:
            return
        if db.get(Family, family_id) is None:
            return
    try:
        record(db, family_id, token, info, client=client)
    except ApiError as exc:
        if exc.code != "purchase_invalid":
            raise


# ---------------------------------------------------------------------------- operations (python -m app.cli ...)
def grant_existing(days: int) -> int:
    """Free days for every family that exists now and has had no grant. Run once, just before enforcement starts."""
    granted = 0
    with get_factory()() as db:
        entitlements.use_billing_service(db)
        end = now() + timedelta(days=days)
        for family_id in db.scalars(select(Family.id).where(Family.deleted_at.is_(None))):
            row = db.get(FamilyAccess, family_id)
            if row is None:
                row = FamilyAccess(family_id=family_id)
                db.add(row)
            if row.comp_end is None:
                row.comp_end, row.updated_at = end, now()
                granted += 1
        db.commit()
    return granted


def send_reminders() -> int:
    """Emails parents 7 days and 1 day before access ends. Each reminder goes once, however often this runs."""
    s = get_settings()
    if not s.billing_enforced:
        return 0
    sent = 0
    with get_factory()() as db:
        family_ids = list(db.scalars(select(Family.id).where(Family.deleted_at.is_(None))))
    for family_id in family_ids:
        with get_factory()() as db:
            entitlements.use_billing_service(db)
            access = entitlements.access_for(db, family_id)
            if access.state not in ("trial", "comp", "active") or access.ends_at is None:
                continue
            days_left = math.ceil((access.ends_at - now()).total_seconds() / 86400)
            due = [d for d in REMINDER_DAYS if days_left <= d]
            if not due:
                continue
            kind = f"{min(due)}d"
            if db.get(BillingReminder, (family_id, kind, access.ends_at)) is not None:
                continue
            people = db.execute(
                select(User.email, User.full_name)
                .join(FamilyMembership, FamilyMembership.user_id == User.id)
                .where(FamilyMembership.family_id == family_id, FamilyMembership.role.in_(["owner", "guardian"]))
            ).all()
            try:
                for address, name in people:
                    email_service.send_access_ending(address, name, access.state, access.ends_at)
            except ApiError:
                log.error("reminder for family %s could not be sent; will retry", family_id)
                continue
            db.add(BillingReminder(family_id=family_id, kind=kind, access_end=access.ends_at))
            db.commit()
            sent += 1
    return sent


def reconcile() -> int:
    """Asks Google again about purchases that are pending, unacknowledged or recently running (missed notifications)."""
    with get_factory()() as db:
        entitlements.use_billing_service(db)
        rows = db.execute(
            select(Subscription.family_id, Subscription.purchase_token).where(
                (Subscription.status == "pending")
                | ((Subscription.status == "active") & (Subscription.acknowledged.is_(False)))
                | ((Subscription.status == "active") & (Subscription.current_period_end > now() - timedelta(days=3)))
            )
        ).all()
    checked = 0
    for family_id, token in rows:
        with get_factory()() as db:
            entitlements.use_billing_service(db)
            try:
                client = play.get_client()
                record(db, family_id, token, client.get_subscription(token), client=client)
                db.commit()
                checked += 1
            except ApiError as exc:
                log.error("could not re-check a purchase of family %s (%s)", family_id, exc.code)
    return checked
