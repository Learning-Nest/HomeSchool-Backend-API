"""The few Google Play Developer API calls billing needs, and verification of Pub/Sub push tokens."""

from __future__ import annotations

import json
import logging
import time
from functools import lru_cache
from urllib.parse import quote

import httpx
import jwt

from app.config import get_settings
from app.errors import ApiError

log = logging.getLogger("app.play")

_API = "https://androidpublisher.googleapis.com/androidpublisher/v3/applications"
_SCOPE = "https://www.googleapis.com/auth/androidpublisher"
_TOKEN_URL = "https://oauth2.googleapis.com/token"
_CERTS_URL = "https://www.googleapis.com/oauth2/v3/certs"


class PlayClient:
    def __init__(self, service_account_json: str, package_name: str):
        self.account = json.loads(service_account_json)
        self.package = package_name
        self._token: str | None = None
        self._expires = 0.0

    def _access_token(self) -> str:
        if self._token and time.time() < self._expires - 60:
            return self._token
        issued = int(time.time())
        assertion = jwt.encode(
            {
                "iss": self.account["client_email"],
                "scope": _SCOPE,
                "aud": _TOKEN_URL,
                "iat": issued,
                "exp": issued + 3600,
            },
            self.account["private_key"],
            algorithm="RS256",
        )
        r = httpx.post(
            _TOKEN_URL,
            data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion},
            timeout=10,
        )
        r.raise_for_status()
        body = r.json()
        self._token, self._expires = body["access_token"], issued + body.get("expires_in", 3600)
        return self._token

    def _call(self, method: str, path: str, **kw) -> httpx.Response:
        try:
            r = httpx.request(
                method,
                f"{_API}/{quote(self.package, safe='')}/{path}",
                headers={"Authorization": f"Bearer {self._access_token()}"},
                timeout=10,
                **kw,
            )
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            # Only the exception type: URLs carry the purchase token.
            log.error("Google Play request failed (%s)", type(exc).__name__)
            raise ApiError(503, "billing_unavailable") from None
        if r.status_code in (400, 404, 410):
            raise ApiError(422, "purchase_invalid")
        if r.status_code >= 300:
            log.error("Google Play answered %s", r.status_code)
            raise ApiError(503, "billing_unavailable")
        return r

    def get_subscription(self, token: str) -> dict:
        return self._call("GET", f"purchases/subscriptionsv2/tokens/{quote(token, safe='')}").json()

    def acknowledge(self, product_id: str, token: str) -> None:
        self._call(
            "POST",
            f"purchases/subscriptions/{quote(product_id, safe='')}/tokens/{quote(token, safe='')}:acknowledge",
            json={},
        )


@lru_cache(maxsize=2)
def _client(service_account_json: str, package_name: str) -> PlayClient:
    return PlayClient(service_account_json, package_name)


def get_client() -> PlayClient:
    s = get_settings()
    secret = s.play_service_account_json.get_secret_value()
    if not secret.lstrip().startswith("{"):  # unset, or still the Terraform placeholder
        raise ApiError(503, "billing_unavailable")
    return _client(secret, s.play_package_name)


@lru_cache(maxsize=1)
def _certs() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(_CERTS_URL)


def verify_push_token(token: str) -> None:
    """Checks the OIDC token Pub/Sub attaches to a push request. Raises 401 unless it is ours."""
    s = get_settings()
    if not (s.play_rtdn_audience and s.play_rtdn_service_account):
        raise ApiError(401, "unauthenticated")
    try:
        key = _certs().get_signing_key_from_jwt(token)
        claims = jwt.decode(token, key.key, algorithms=["RS256"], audience=s.play_rtdn_audience)
    except (jwt.PyJWTError, jwt.PyJWKClientError):
        raise ApiError(401, "unauthenticated") from None
    if (
        claims.get("iss") not in ("https://accounts.google.com", "accounts.google.com")
        or claims.get("email") != s.play_rtdn_service_account
        or claims.get("email_verified") is not True
    ):
        raise ApiError(401, "unauthenticated")
