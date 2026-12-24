"""Billing: the free trial, what view-only refuses, Google Play purchases and notifications, reminders."""

from __future__ import annotations

import base64
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import SecretStr
from sqlalchemy import text

from app.config import get_settings
from app.errors import ApiError
from app.services import billing, entitlements, play
from app.services import email as email_service
from tests.helpers import correct_answers, start


class FakePlay:
    """Stands in for the Google Play Developer API."""

    def __init__(self):
        self.purchases: dict[str, dict] = {}
        self.acknowledged: list[str] = []
        self.fail_acknowledge = False

    def add(self, token, *, days=30, family_id=None, state="SUBSCRIPTION_STATE_ACTIVE", product="family", linked=None):
        info = {
            "subscriptionState": state,
            "acknowledgementState": "ACKNOWLEDGEMENT_STATE_PENDING",
            "lineItems": [
                {
                    "productId": product,
                    "expiryTime": (datetime.now(UTC) + timedelta(days=days)).isoformat().replace("+00:00", "Z"),
                    "offerDetails": {"basePlanId": "monthly"},
                }
            ],
        }
        if family_id:
            info["externalAccountIdentifiers"] = {"obfuscatedExternalAccountId": family_id}
        if linked:
            info["linkedPurchaseToken"] = linked
        self.purchases[token] = info
        return token

    def get_subscription(self, token):
        if token not in self.purchases:
            raise ApiError(422, "purchase_invalid")
        return self.purchases[token]

    def acknowledge(self, product_id, token):
        if self.fail_acknowledge:
            raise ApiError(503, "billing_unavailable")
        self.acknowledged.append(token)


@pytest.fixture(autouse=True)
def billing_on(monkeypatch, database):
    s = get_settings()
    monkeypatch.setattr(s, "billing_enforced", True)
    monkeypatch.setattr(s, "phone_hash_key", SecretStr("test-phone-hash-key-0123456789-abcdef"))
    yield s


@pytest.fixture
def store(monkeypatch):
    fake = FakePlay()
    monkeypatch.setattr(play, "get_client", lambda: fake)
    monkeypatch.setattr(play, "verify_push_token", lambda token: None)
    return fake


def sql(database, statement, **params):
    with database["admin"].begin() as c:
        result = c.execute(text(statement), params)
        return result.fetchall() if result.returns_rows else []


def end_free_time(database, parent, ago_days=1):
    sql(
        database,
        "update family_access set trial_end = now() - make_interval(days => :d), comp_end = null where family_id = :f",
        d=ago_days,
        f=parent.family_id,
    )


def status(parent):
    r = parent.get("/v1/billing/subscription")
    assert r.status_code == 200, r.text
    return r.json()


def buy(parent, token):
    return parent.post("/v1/billing/play/verify", json={"family_id": parent.family_id, "purchase_token": token})


def days_left(body):
    return (
        datetime.fromisoformat(body["access_ends_at"].replace("Z", "+00:00")) - datetime.now(UTC)
    ).total_seconds() / 86400


def notify(client, data):
    payload = base64.b64encode(json.dumps({"packageName": "in.homeschoolapp.homeschooling", **data}).encode()).decode()
    return client.post(
        "/v1/webhooks/play-rtdn", headers={"Authorization": "Bearer push"}, json={"message": {"data": payload}}
    )


def error(r):
    return r.json()["error"]["code"]


# ---------------------------------------------------------------------------- free trial
def test_sms_verification_starts_a_30_day_trial(make_parent):
    body = status(make_parent())
    assert body["state"] == "trial" and body["can_use"] and not body["trial_eligible"]
    assert 29.9 < days_left(body) <= 30


@pytest.mark.parametrize("spelling", ["+919812345678", "9812345678", "09812345678", "00919812345678"])
def test_a_phone_number_gets_one_trial_only_even_after_the_account_is_deleted(make_parent, database, spelling):
    first = make_parent()
    sql(database, "delete from families where id = :f", f=first.family_id)  # account gone: the ledger must remain
    assert sql(database, "select count(*) from trial_ledger")[0][0] == 1
    second = make_parent(verified=False)
    r = second.post(f"/v1/families/{second.family_id}/guardian-verification", json={"phone": spelling})
    assert r.status_code == 201, r.text
    r = second.post(
        f"/v1/families/{second.family_id}/guardian-verification/confirm",
        json={
            "verification_id": r.json()["verification_id"],
            "code": r.json()["dev_code"],
            "declaration_accepted": True,
            "notice_version": "2026-09-draft",
        },
    )
    assert r.status_code == 200, r.text
    assert status(second)["state"] == "view_only"


def test_email_verification_gives_no_trial_but_sms_can_still_be_used_later(make_parent):
    p = make_parent(verified=False)
    r = p.post(f"/v1/families/{p.family_id}/guardian-verification", json={"channel": "email"})
    r = p.post(
        f"/v1/families/{p.family_id}/guardian-verification/confirm",
        json={
            "verification_id": r.json()["verification_id"],
            "code": r.json()["dev_code"],
            "declaration_accepted": True,
            "notice_version": "2026-09-draft",
        },
    )
    assert r.status_code == 200, r.text
    body = status(p)
    assert body["state"] == "view_only" and body["trial_eligible"]
    p.verify_guardian()
    assert status(p)["state"] == "trial"


# ---------------------------------------------------------------------------- view-only
def test_view_only_refuses_new_work_but_keeps_the_past(client, parent, database):
    child = parent.add_child(level="L2")
    headers = parent.child_headers(child["id"])
    activity = parent.get("/v1/activities", params={"limit": 100}).json()[0]
    open_session = start(client, headers, child["id"], activity["id"], op="11111111-1111-1111-1111-111111111111")
    assert open_session.status_code == 201, open_session.text

    end_free_time(database, parent)
    body = status(parent)
    assert body["state"] == "view_only" and not body["can_use"]

    other = parent.get("/v1/activities", params={"limit": 100}).json()[1]
    r = start(client, headers, child["id"], other["id"])
    assert r.status_code == 403 and error(r) == "subscription_required"
    r = parent.post(f"/v1/families/{parent.family_id}/children", json={"display_name": "B", "level_code": "L2"})
    assert r.status_code == 403 and error(r) == "subscription_required"
    r = parent.post(
        f"/v1/children/{child['id']}/plan/items",
        json={"activity_id": other["id"], "scheduled_date": "2026-12-28"},
    )
    assert r.status_code == 403 and error(r) == "subscription_required", r.text

    # Started work can be finished, and everything stays readable.
    again = start(client, headers, child["id"], activity["id"], op="11111111-1111-1111-1111-111111111111")
    assert again.status_code == 200, again.text
    r = client.post(
        f"/v1/sessions/{open_session.json()['id']}/submit",
        headers=headers,
        json={
            "answers": correct_answers(activity["slug"]),
            "hints_used": 0,
            "parent_assist": False,
            "duration_sec": 60,
        },
    )
    assert r.status_code == 200, r.text
    assert parent.get(f"/v1/families/{parent.family_id}/children").status_code == 200


def test_nothing_is_refused_while_billing_is_not_enforced(parent, database, billing_on, monkeypatch):
    end_free_time(database, parent)
    monkeypatch.setattr(billing_on, "billing_enforced", False)
    parent.add_child()
    body = status(parent)
    assert body["state"] == "view_only" and body["can_use"] and not body["enforced"]


def test_at_most_four_children(parent):
    for name in "ABCD":
        parent.add_child(name)
    r = parent.post(f"/v1/families/{parent.family_id}/children", json={"display_name": "E", "level_code": "L2"})
    assert r.status_code == 403 and error(r) == "child_limit_reached"


# ---------------------------------------------------------------------------- purchases
def test_buying_during_the_trial_keeps_the_unused_days(parent, store):
    r = buy(parent, store.add("token-aaaaaaaaaa", days=30, family_id=parent.family_id))
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "active" and 59.8 < days_left(r.json()) <= 60
    assert store.acknowledged == ["token-aaaaaaaaaa"]
    assert r.json()["base_plan_id"] == "monthly"
    # A top-up: Google's new expiry already includes the old paid time; the carried-over free days stay once.
    store.add("token-bbbbbbbbbb", days=60, family_id=parent.family_id, linked="token-aaaaaaaaaa")
    body = buy(parent, "token-bbbbbbbbbb").json()
    assert 89.8 < days_left(body) <= 90
    assert buy(parent, "token-bbbbbbbbbb").json()["access_ends_at"] == body["access_ends_at"]  # repeating is harmless


def test_a_purchase_cannot_be_used_by_another_family(make_parent, store, database):
    a, b = make_parent(), make_parent()
    token = store.add("token-cccccccccc", family_id=a.family_id)
    assert buy(a, token).status_code == 200
    r = buy(b, token)
    assert r.status_code == 422 and error(r) == "purchase_invalid"
    r = b.post("/v1/billing/play/verify", json={"family_id": a.family_id, "purchase_token": token})
    assert r.status_code == 404


def test_unknown_or_other_product_purchases_are_refused(parent, store):
    assert error(buy(parent, "token-unknown-000")) == "purchase_invalid"
    token = store.add("token-dddddddddd", product="something_else")
    assert error(buy(parent, token)) == "purchase_invalid"


def test_grace_applies_to_paid_plans_and_not_to_the_trial(parent, store, database):
    end_free_time(database, parent)
    buy(parent, store.add("token-eeeeeeeeee", days=30, family_id=parent.family_id))
    sql(database, "update subscriptions set current_period_end = now() - interval '2 days', bonus_seconds = 0")
    assert status(parent)["state"] == "grace" and status(parent)["can_use"]
    sql(database, "update subscriptions set current_period_end = now() - interval '4 days'")
    assert status(parent)["state"] == "view_only"


def test_pending_payment_gives_nothing_yet(parent, store, database):
    end_free_time(database, parent)
    token = store.add("token-ffffffffff", family_id=parent.family_id, state="SUBSCRIPTION_STATE_PENDING")
    assert buy(parent, token).json()["state"] == "view_only"
    assert store.acknowledged == []
    store.purchases[token]["subscriptionState"] = "SUBSCRIPTION_STATE_ACTIVE"
    assert billing.reconcile() == 1
    assert status(parent)["state"] == "active" and store.acknowledged == [token]


def test_failed_acknowledgement_is_retried(parent, store):
    store.fail_acknowledge = True
    assert buy(parent, store.add("token-gggggggggg", family_id=parent.family_id)).status_code == 200
    store.fail_acknowledge = False
    billing.reconcile()
    assert store.acknowledged == ["token-gggggggggg"]


def test_the_status_is_for_parents_only(parent, client):
    child = parent.add_child()
    headers = parent.child_headers(child["id"])
    assert client.get("/v1/billing/subscription", headers=headers).status_code == 403
    assert client.get("/v1/billing/subscription").status_code == 401


# ---------------------------------------------------------------------------- notifications from Google
def test_notification_records_a_purchase_and_a_refund_ends_it(client, parent, store, database):
    end_free_time(database, parent)
    token = store.add("token-hhhhhhhhhh", family_id=parent.family_id)
    for _ in range(2):  # Pub/Sub may deliver twice
        assert notify(client, {"subscriptionNotification": {"purchaseToken": token}}).status_code == 204
    assert status(parent)["state"] == "active"
    assert sql(database, "select count(*) from subscriptions")[0][0] == 1
    assert notify(client, {"voidedPurchaseNotification": {"purchaseToken": token}}).status_code == 204
    assert status(parent)["state"] == "view_only"
    notify(client, {"subscriptionNotification": {"purchaseToken": token}})  # late delivery must not revive it
    assert status(parent)["state"] == "view_only"


def test_notification_needs_googles_signature(client, monkeypatch):
    assert client.post("/v1/webhooks/play-rtdn", json={"message": {"data": ""}}).status_code == 401
    r = client.post("/v1/webhooks/play-rtdn", headers={"Authorization": "Bearer forged"}, json={"message": {}})
    assert r.status_code == 401


# ---------------------------------------------------------------------------- operations
def test_existing_families_get_three_months_once(parent, database):
    end_free_time(database, parent)
    assert billing.grant_existing(90) == 1
    body = status(parent)
    assert body["state"] == "comp" and 89.9 < days_left(body) <= 90
    assert billing.grant_existing(90) == 0


def test_reminders_go_once_at_7_days_and_once_at_1_day(parent, database):
    email_service.OUTBOX.clear()
    assert billing.send_reminders() == 0
    sql(database, "update family_access set trial_end = now() + interval '6 days'")
    assert billing.send_reminders() == 1 and billing.send_reminders() == 0
    sql(database, "update family_access set trial_end = now() + interval '20 hours'")
    assert billing.send_reminders() == 1 and billing.send_reminders() == 0
    assert len(email_service.OUTBOX) == 2
    assert "free period ends on" in str(email_service.OUTBOX[-1])


def test_row_level_security_hides_other_families_billing(make_parent, database):
    from app import db as app_db

    a, b = make_parent(), make_parent()
    billing.grant_existing(90)  # both now have a row (they share a test phone number, so only one had a trial)
    with app_db.get_factory()() as session:
        app_db.set_rls_identity(session, user_id=uuid.UUID(a.user_id), family_id=None)
        seen = {str(r[0]) for r in session.execute(text("select family_id from family_access"))}
        assert seen == {a.family_id} and b.family_id not in seen
        entitlements.use_billing_service(session)
        assert len(list(session.execute(text("select family_id from family_access")))) == 2
