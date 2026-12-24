"""Who may do what under billing.

State of a family, first match wins:
  active     a paid period (plus any carried-over free days) is running
  trial      inside the 30-day free trial
  comp       inside the free period given to families who joined before billing
  grace      a paid period ended less than BILLING_GRACE_DAYS ago
  view_only  everything else: past work stays visible, nothing new can be started, nothing is deleted

Nothing is refused unless BILLING_ENFORCED=true.
"""

from __future__ import annotations

import hashlib
import hmac
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import ApiError
from app.models import Child, FamilyAccess, Subscription, TrialLedger
from app.security import now


@dataclass(frozen=True)
class Access:
    state: str
    ends_at: datetime | None  # when the current state stops (for view_only: when access stopped, if it ever ran)
    grace_ends_at: datetime | None = None

    @property
    def can_use(self) -> bool:
        return self.state != "view_only"


def use_billing_service(db: Session) -> None:
    """Lets the webhook and the scheduled job reach billing rows of any family, for the current transaction only."""
    db.execute(text("select set_config('app.billing_service', 'on', true)"))


def paid_end(db: Session, family_id: uuid.UUID) -> datetime | None:
    rows = db.scalars(
        select(Subscription).where(
            Subscription.family_id == family_id,
            Subscription.status == "active",
            Subscription.current_period_end.is_not(None),
        )
    )
    return max((s.current_period_end + timedelta(seconds=s.bonus_seconds) for s in rows), default=None)


def running_base_plan(db: Session, family_id: uuid.UUID) -> str | None:
    return db.scalar(
        select(Subscription.base_plan_id)
        .where(
            Subscription.family_id == family_id,
            Subscription.status == "active",
            Subscription.current_period_end > now(),
        )
        .order_by(Subscription.current_period_end.desc())
        .limit(1)
    )


def free_period(db: Session, family_id: uuid.UUID) -> tuple[str, datetime] | None:
    """The free period (trial or existing-family grant) that ends last, whether or not it is over."""
    row = db.get(FamilyAccess, family_id)
    if row is None:
        return None
    ends = [(kind, end) for kind, end in (("trial", row.trial_end), ("comp", row.comp_end)) if end is not None]
    return max(ends, key=lambda e: e[1]) if ends else None


def access_for(db: Session, family_id: uuid.UUID, at: datetime | None = None) -> Access:
    at = at or now()
    paid = paid_end(db, family_id)
    if paid is not None and at < paid:
        return Access("active", paid)
    free = free_period(db, family_id)
    if free is not None and at < free[1]:
        return Access(free[0], free[1])
    if paid is not None:
        grace_end = paid + timedelta(days=get_settings().billing_grace_days)
        if at < grace_end:
            return Access("grace", paid, grace_end)
    ended = max((d for d in (paid, free[1] if free else None) if d is not None), default=None)
    return Access("view_only", ended)


def may_use(db: Session, family_id: uuid.UUID) -> bool:
    return not get_settings().billing_enforced or access_for(db, family_id).can_use


def require_access(db: Session, family_id: uuid.UUID) -> None:
    if not may_use(db, family_id):
        raise ApiError(403, "subscription_required")


def require_child_slot(db: Session, family_id: uuid.UUID) -> None:
    s = get_settings()
    if not s.billing_enforced:
        return
    count = db.scalar(
        select(func.count()).select_from(Child).where(Child.family_id == family_id, Child.deleted_at.is_(None))
    )
    if count >= s.billing_max_children:
        raise ApiError(403, "child_limit_reached")


# ---------------------------------------------------------------------------- free trial
def normalize_phone(phone: str) -> str:
    """One spelling per number, so +91 98765 43210, 098765 43210 and 9876543210 are the same phone (India first)."""
    digits = "".join(c for c in phone if c.isdigit())
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10:
        digits = "91" + digits
    return digits


def phone_hash(phone: str) -> str | None:
    """Keyed hash of the number. None when no key is configured (then no trial can be granted)."""
    key = get_settings().phone_hash_key.get_secret_value()
    if not key:
        return None
    return hmac.new(key.encode(), normalize_phone(phone).encode(), hashlib.sha256).hexdigest()


def trial_eligible(db: Session, family_id: uuid.UUID) -> bool:
    row = db.get(FamilyAccess, family_id)
    return (row is None or row.trial_start is None) and paid_end(db, family_id) is None


def grant_trial(db: Session, family_id: uuid.UUID, hashed_phone: str | None) -> bool:
    """One trial per family and per phone number. Returns True when a trial started now."""
    if hashed_phone is None or not trial_eligible(db, family_id):
        return False
    claimed = db.execute(
        insert(TrialLedger)
        .values(phone_hash=hashed_phone)
        .on_conflict_do_nothing(index_elements=["phone_hash"])
        .returning(TrialLedger.phone_hash)
    ).first()
    if claimed is None:
        return False
    row = db.get(FamilyAccess, family_id)
    if row is None:
        row = FamilyAccess(family_id=family_id)
        db.add(row)
    row.trial_start = now()
    row.trial_end = row.trial_start + timedelta(days=get_settings().billing_trial_days)
    row.updated_at = row.trial_start
    db.flush()
    return True
