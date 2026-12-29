"""Unit tests for the MSG91 OTP delivery provider (app.services.otp._deliver_msg91).

This module mocks the network call and never touches the database, unlike most of this suite - the
conftest.py `_clean` fixture is autouse and depends on a real Postgres instance, which this pure-unit
module doesn't need, so it's shadowed below with a no-op of the same name.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
from unittest.mock import MagicMock, patch

import pytest
from pydantic import SecretStr

from app.config import Settings
from app.errors import ApiError
from app.services.otp import _deliver_msg91, deliver, new_code


@pytest.fixture(autouse=True)
def _clean():  # shadows conftest.py's DB-backed autouse fixture of the same name
    yield


def _settings(**overrides) -> Settings:
    base: dict = {
        "app_env": "test",
        "jwt_secret": SecretStr("test-only-jwt-secret-0123456789-abcdefghijklmnop"),
        "msg91_auth_key": SecretStr("super-secret-authkey"),
        "msg91_template_id": "tmpl-123",
        "otp_ttl_minutes": 10,
    }
    base.update(overrides)
    return Settings(**base)


def _mock_response(payload: dict) -> MagicMock:
    resp = MagicMock()
    resp.read.return_value = json.dumps(payload).encode()
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False
    return resp


def test_deliver_msg91_builds_request_correctly_and_keeps_authkey_out_of_the_url():
    s = _settings()
    with patch(
        "app.services.otp.urllib.request.urlopen",
        return_value=_mock_response({"type": "success", "message": "req-id"}),
    ) as mock_urlopen:
        _deliver_msg91("+919876543210", "482915", s)

    req = mock_urlopen.call_args[0][0]
    assert req.get_method() == "POST"
    assert req.full_url == (
        "https://control.msg91.com/api/v5/otp?template_id=tmpl-123&mobile=919876543210&otp=482915&otp_length=6&otp_expiry=10"
    )
    headers = dict(req.headers)
    assert headers["Authkey"] == "super-secret-authkey"
    assert "super-secret-authkey" not in req.full_url  # the secret goes in a header, never the URL


def test_deliver_msg91_error_response_raises_delivery_failed():
    s = _settings()
    with patch(
        "app.services.otp.urllib.request.urlopen",
        return_value=_mock_response({"type": "error", "message": "invalid template"}),
    ):
        with pytest.raises(ApiError) as exc:
            _deliver_msg91("+919876543210", "482915", s)
    assert exc.value.code == "delivery_failed"


def test_deliver_msg91_network_error_raises_delivery_failed():
    s = _settings()
    with patch(
        "app.services.otp.urllib.request.urlopen",
        side_effect=urllib.error.URLError("boom"),
    ):
        with pytest.raises(ApiError) as exc:
            _deliver_msg91("+919876543210", "482915", s)
    assert exc.value.code == "delivery_failed"


def test_deliver_msg91_malformed_json_response_raises_delivery_failed():
    s = _settings()
    bad_resp = MagicMock()
    bad_resp.read.return_value = b"not json"
    bad_resp.__enter__.return_value = bad_resp
    bad_resp.__exit__.return_value = False
    with patch("app.services.otp.urllib.request.urlopen", return_value=bad_resp):
        with pytest.raises(ApiError) as exc:
            _deliver_msg91("+919876543210", "482915", s)
    assert exc.value.code == "delivery_failed"


@pytest.mark.parametrize("code", ["4829", "482915", "482915073"])
def test_deliver_msg91_tells_msg91_the_length_of_our_code(code):
    with patch(
        "app.services.otp.urllib.request.urlopen",
        return_value=_mock_response({"type": "success"}),
    ) as mock_urlopen:
        _deliver_msg91("+919876543210", code, _settings())

    query = urllib.parse.parse_qs(urllib.parse.urlsplit(mock_urlopen.call_args[0][0].full_url).query)
    assert query["otp"] == [code]
    assert query["otp_length"] == [str(len(code))]


def test_deliver_with_msg91_provider_sends_a_generated_six_digit_code():
    s = _settings(otp_provider="msg91", otp_static_test_code=None)
    with (
        patch("app.services.otp.get_settings", return_value=s),
        patch(
            "app.services.otp.urllib.request.urlopen",
            return_value=_mock_response({"type": "success"}),
        ) as mock_urlopen,
    ):
        code = new_code()
        deliver("+919876543210", code)

    assert len(code) == 6 and code.isdigit()
    url = mock_urlopen.call_args[0][0].full_url
    assert f"otp={code}&otp_length=6" in url


def _nonprod(**overrides) -> Settings:
    return _settings(
        app_env="nonprod",
        otp_provider="msg91",
        db_password=SecretStr("not-a-real-password"),
        db_sslmode="require",
        cors_origins="https://admin.example.org",
        # Set explicitly: in a full run, earlier tests leave their environment variables behind.
        expose_dev_otp=False,
        otp_static_test_code=None,
        billing_enforced=False,
        ai_image_enabled=False,
        email_provider="console",
        **overrides,
    )


def test_deployed_msg91_settings_are_accepted_when_key_and_template_are_set():
    assert _nonprod().otp_provider == "msg91"


@pytest.mark.parametrize("missing", [{"msg91_auth_key": SecretStr("")}, {"msg91_template_id": ""}])
def test_deployed_msg91_settings_need_both_key_and_template(missing):
    with pytest.raises(ValueError, match="MSG91_AUTH_KEY and MSG91_TEMPLATE_ID"):
        _nonprod(**missing)
