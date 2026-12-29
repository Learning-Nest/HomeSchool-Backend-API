"""Forgot password with an SMS code to the number verified for the account."""

from __future__ import annotations

import uuid

import pytest
from pydantic import SecretStr
from sqlalchemy import text

from app import ratelimit
from app.config import get_settings
from app.services import email as email_service

PW = "correct-horse-battery"
NEW_PW = "a-brand-new-passphrase"
PHONE = "+919812345678"  # the number Parent.verify_guardian uses


@pytest.fixture(autouse=True)
def _phone_key(monkeypatch, database):
    monkeypatch.setattr(get_settings(), "phone_hash_key", SecretStr("test-phone-hash-key-0123456789-abcdef"))
    email_service.OUTBOX.clear()
    yield
    email_service.OUTBOX.clear()


def _start(client, email, phone=PHONE):
    r = client.post("/v1/auth/forgot-password/sms", json={"email": email, "phone": phone})
    assert r.status_code == 202, r.text
    return r.json()


def _confirm(client, reset_id, code, password=NEW_PW):
    return client.post(
        "/v1/auth/reset-password/sms", json={"reset_id": reset_id, "code": code, "new_password": password}
    )


def _login(client, email, password):
    return client.post("/v1/auth/login", json={"email": email, "password": password})


def _wrong(code: str) -> str:
    return f"{(int(code) + 1) % 10**6:06d}"


def test_reset_changes_the_password_signs_out_and_tells_the_owner(client, make_parent):
    p = make_parent()
    started = _start(client, p.email)
    assert _confirm(client, started["reset_id"], started["dev_code"]).status_code == 204
    assert _login(client, p.email, PW).status_code == 401
    assert _login(client, p.email, NEW_PW).status_code == 200
    old = client.post("/v1/auth/refresh", json={"refresh_token": p.tokens["refresh_token"]})
    assert old.status_code == 401
    assert [m.to for m in email_service.OUTBOX] == [p.email]
    assert _confirm(client, started["reset_id"], started["dev_code"]).status_code == 422  # single use


def test_wrong_number_or_unknown_email_looks_the_same_and_sends_nothing(client, make_parent, database):
    p = make_parent()
    wrong_number = _start(client, p.email, "+919800000000")
    unknown = _start(client, "nobody@example.com")
    for body in (wrong_number, unknown):
        assert body["dev_code"] is None and body["expires_in"] == 600
        r = _confirm(client, body["reset_id"], "123456")
        assert r.status_code == 422 and r.json()["error"]["code"] == "otp_invalid"
    with database["admin"].connect() as conn:
        assert conn.execute(text("select count(*) from password_reset_codes")).scalar() == 0


def test_a_parent_who_never_verified_a_number_gets_no_code(client, make_parent):
    p = make_parent(verified=False, pin=False)
    assert _start(client, p.email)["dev_code"] is None


def test_attempts_are_limited_and_counted(client, make_parent):
    p = make_parent()
    started = _start(client, p.email)
    for _ in range(get_settings().otp_max_attempts):
        assert _confirm(client, started["reset_id"], _wrong(started["dev_code"])).status_code == 422
    assert _confirm(client, started["reset_id"], started["dev_code"]).status_code == 422
    assert _login(client, p.email, PW).status_code == 200


def test_only_the_newest_code_works_and_sends_are_limited_without_memory(client, make_parent):
    p = make_parent()
    first = _start(client, p.email)
    second = _start(client, p.email)
    third = _start(client, p.email)
    assert third["dev_code"] is not None
    ratelimit.reset()  # as if the next request reached another replica
    assert _start(client, p.email)["dev_code"] is None
    assert _confirm(client, first["reset_id"], first["dev_code"]).status_code == 422
    assert _confirm(client, second["reset_id"], second["dev_code"]).status_code == 422
    assert _confirm(client, third["reset_id"], third["dev_code"]).status_code == 204


def test_expired_code_is_refused(client, make_parent, database):
    p = make_parent()
    started = _start(client, p.email)
    with database["admin"].begin() as conn:
        conn.execute(text("update password_reset_codes set expires_at = now() - interval '1 minute'"))
    assert _confirm(client, started["reset_id"], started["dev_code"]).status_code == 422


def test_the_shared_test_code_is_never_used_for_password_reset(client, make_parent, monkeypatch):
    p = make_parent()
    monkeypatch.setattr(get_settings(), "otp_static_test_code", "482915")
    codes = {_start(client, p.email)["dev_code"] for _ in range(3)}
    assert codes != {"482915"}


def test_unavailable_without_a_phone_key(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "phone_hash_key", SecretStr(""))
    r = client.post("/v1/auth/forgot-password/sms", json={"email": f"{uuid.uuid4().hex}@example.com", "phone": PHONE})
    assert r.status_code == 503
