"""Application settings.

Precedence (highest first): real environment variables (for example from Azure Container Apps / Key Vault),
then the env file for the selected environment (.env.dev, .env.nonprod, .env.prod, .env.test; in dev/test also the
untracked .env.local), then defaults.
The environment is chosen with APP_ENV (dev | nonprod | prod | test). Secrets never live in the env files.
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

AppEnv = Literal["dev", "nonprod", "prod", "test"]
PLACEHOLDER_SECRETS = {"", "change-me", "changeme", "dev-secret-change-me"}


def env_file_for(app_env: str) -> str:
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), f".env.{app_env}")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore", case_sensitive=False)

    app_env: AppEnv = "dev"
    app_name: str = "homeschool-api"
    log_level: str = "INFO"
    log_json: bool = True

    # HTTP
    cors_origins: str = ""  # comma separated
    trusted_hosts: str = "*"

    # Database (components are used unless DATABASE_URL is set)
    database_url: str | None = None
    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "homeschool"
    db_user: str = "homeschool"
    db_password: SecretStr = SecretStr("")
    db_sslmode: str = "prefer"
    db_pool_size: int = 5
    db_max_overflow: int = 5

    # Tokens
    jwt_secret: SecretStr = SecretStr("dev-secret-change-me")
    jwt_issuer: str = "homeschool-api"
    access_token_minutes: int = 15
    refresh_token_days: int = 30
    child_token_minutes: int = 60
    elevation_minutes: int = 5

    # Guardian verification (OTP + declaration is the MVP method, see 23_COMPLIANCE_DPDP)
    otp_provider: Literal["console", "webhook", "msg91", "disabled"] = (
        "console"  # console = writes the code to the log (dev/test/nonprod only)
    )
    otp_webhook_url: str | None = None  # webhook = POST {"to", "message"} to your SMS gateway
    otp_webhook_token: SecretStr = SecretStr("")
    msg91_auth_key: SecretStr = SecretStr("")  # msg91 = deliver via MSG91's v5 Send OTP API (docs.msg91.com/otp)
    msg91_template_id: str | None = None  # a pre-approved MSG91 template containing the ##OTP## variable
    # Transactional email: guardian verification codes ("email me a code") and forgot-password temporary passwords.
    # console = writes the message to the application log (dev/test/nonprod only, refused in prod by config).
    email_provider: Literal["console", "smtp", "disabled"] = "console"
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_security: Literal["starttls", "ssl", "none"] = "starttls"  # 587 -> starttls, 465 -> ssl
    smtp_username: str | None = None
    smtp_password: SecretStr = SecretStr("")  # secret: Key Vault / real env var, never an env file
    email_from: str | None = None  # e.g. "LearnNest <verification@yourdomain.org>"
    email_brand: str = "LearnNest"  # the app name used in email subjects and bodies
    lesson_pass_score: float = 0.6  # a scored activity counts as passed for textbook progress at or above this (0-1)
    # How a NEW family's activities are chosen: parent (parents plan, the original behaviour) or system (LearnNest
    # releases new activities every day, see app/services/daily.py). Existing families keep their own setting.
    new_family_plan_mode: Literal["parent", "system"] = "parent"
    temp_password_minutes: int = 60  # how long a forgot-password temporary password stays valid
    otp_ttl_minutes: int = 10
    otp_max_attempts: int = 5
    expose_dev_otp: bool = False  # returns the code in the API response: local development only
    otp_static_test_code: str | None = None  # TESTING ONLY: forces every generated OTP to this fixed
    # value, so a whole group of testers can share one known code instead of each needing real delivery.
    # Never allowed when APP_ENV=prod (guarded below): would let anyone verify as guardian for any phone
    # number without ever receiving anything.
    declaration_notice_version: str = "2026-09-draft"

    # Billing: 30-day trial, then fixed-period (prepaid) Google Play plans. Nothing is refused until billing_enforced.
    billing_enforced: bool = False
    billing_trial_days: int = 30
    billing_grace_days: int = 3  # paid plans only
    billing_max_children: int = 4
    phone_hash_key: SecretStr = SecretStr("")  # secret; changing it forgets which numbers have had a trial
    play_package_name: str = "in.homeschoolapp.homeschooling"
    play_product_id: str = "family"  # the one subscription in Play Console, with three prepaid base plans
    play_service_account_json: SecretStr = SecretStr("")  # secret: Google service account with access to the app
    play_rtdn_audience: str = ""  # audience configured on the Pub/Sub push subscription
    play_rtdn_service_account: str = ""  # e-mail of the service account Pub/Sub signs pushes with

    # Activity images (Azure Blob Storage in deployed environments; local files for development and tests)
    storage_backend: Literal["local", "azure"] = "local"
    storage_account_url: str | None = None  # https://<account>.blob.core.windows.net
    storage_container: str = "activity-images"
    azure_client_id: str | None = None  # client id of the user-assigned managed identity that owns the storage roles
    storage_local_dir: str = ".local-assets"
    asset_url_ttl_seconds: int = 3600  # how long a download link in an activity response stays valid
    asset_max_upload_bytes: int = 5 * 1024 * 1024
    asset_max_per_activity: int = 30
    asset_max_bytes_per_activity: int = 5 * 1024 * 1024  # stored (re-encoded) bytes
    # A scene needs several small pictures, so an activity that has one gets more room.
    asset_max_per_scene_activity: int = 60
    asset_max_bytes_per_scene_activity: int = 10 * 1024 * 1024
    asset_max_side_px: int = 1024
    public_base_url: str = (
        ""  # only for the local storage backend: prefix of download links (e.g. http://10.0.2.2:8000)
    )

    # AI pictures: the CustomAI service makes the picture; this API checks who may ask and passes the request on.
    ai_image_enabled: bool = False  # switch on only once the service is deployed and its address and key are set
    ai_service_url: str = ""  # e.g. https://ca-hs-dev-ai.internal.<domain> (private address inside the environment)
    ai_service_api_key: SecretStr = SecretStr("")
    ai_request_timeout_seconds: float = 150.0  # a picture takes up to a minute or so
    ai_max_concurrent_generations: int = 4  # pictures being made at one moment by this replica
    ai_image_daily_limit_per_user: int = 0  # 0 = no limit
    # Pictures one person can save per hour (uploads and generated pictures share it; library reuse has its own count).
    asset_upload_limit_per_hour: int = 600

    # Features and client policy
    min_app_version: str = "0.1.0"
    enable_recommendations: bool = True
    seed_on_startup: bool = False
    seed_bundle_path: str | None = None

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def sqlalchemy_url(self) -> str | URL:
        if self.database_url:
            return self.database_url
        return URL.create(
            "postgresql+psycopg",
            username=self.db_user,
            password=self.db_password.get_secret_value() or None,
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
            query={"sslmode": self.db_sslmode},
        )

    @property
    def is_deployed(self) -> bool:
        return self.app_env in ("nonprod", "prod")

    @model_validator(mode="after")
    def _guard_deployed_environments(self) -> Settings:
        if self.is_deployed:
            secret = self.jwt_secret.get_secret_value()
            if secret in PLACEHOLDER_SECRETS or len(secret) < 32:
                raise ValueError("JWT_SECRET must be set to a random value of at least 32 characters in nonprod/prod")
            if self.expose_dev_otp:
                raise ValueError("EXPOSE_DEV_OTP must be false in nonprod/prod")
            if "*" in self.cors_origin_list:
                raise ValueError("CORS_ORIGINS must list explicit origins in nonprod/prod")
            if not self.database_url and not self.db_password.get_secret_value():
                raise ValueError("DB_PASSWORD (or DATABASE_URL) must be set in nonprod/prod")
            if self.db_sslmode in ("disable", "allow", "prefer"):
                raise ValueError("DB_SSLMODE must be require or stronger in nonprod/prod")
            if self.app_env == "prod" and self.otp_provider not in ("webhook", "msg91"):
                raise ValueError(
                    "OTP_PROVIDER must be webhook or msg91 in prod (the console provider writes codes to the log)"
                )
            if self.app_env == "prod" and self.otp_static_test_code:
                raise ValueError("OTP_STATIC_TEST_CODE must never be set in prod")
            if self.otp_provider == "webhook" and not (self.otp_webhook_url or "").startswith("https://"):
                raise ValueError("OTP_WEBHOOK_URL must be an https URL when OTP_PROVIDER=webhook")
            if self.otp_provider == "msg91" and not (self.msg91_auth_key.get_secret_value() and self.msg91_template_id):
                raise ValueError("MSG91_AUTH_KEY and MSG91_TEMPLATE_ID must both be set when OTP_PROVIDER=msg91")
        if self.is_deployed and self.billing_enforced:
            if len(self.phone_hash_key.get_secret_value()) < 32:
                raise ValueError("PHONE_HASH_KEY must be at least 32 characters when BILLING_ENFORCED=true")
            if not self.play_service_account_json.get_secret_value().lstrip().startswith("{"):
                raise ValueError("PLAY_SERVICE_ACCOUNT_JSON must be set when BILLING_ENFORCED=true")
        if self.app_env == "prod" and self.email_provider != "smtp":
            raise ValueError("EMAIL_PROVIDER must be smtp in prod (the console provider writes messages to the log)")
        return self

    @model_validator(mode="after")
    def _check_ai_settings(self) -> Settings:
        if self.ai_image_enabled:
            url = self.ai_service_url
            if not url.startswith(("https://", "http://")):
                raise ValueError("AI_SERVICE_URL must be an http(s) URL when AI_IMAGE_ENABLED=true")
            if self.is_deployed and not url.startswith("https://"):
                raise ValueError("AI_SERVICE_URL must be an https URL in nonprod/prod")
            if len(self.ai_service_api_key.get_secret_value()) < 24:
                raise ValueError("AI_SERVICE_API_KEY must be set (at least 24 characters) when AI_IMAGE_ENABLED=true")
        if self.ai_max_concurrent_generations < 1 or self.ai_image_daily_limit_per_user < 0:
            raise ValueError("AI_MAX_CONCURRENT_GENERATIONS must be at least 1 and AI_IMAGE_DAILY_LIMIT_PER_USER at least 0")
        return self

    @model_validator(mode="after")
    def _check_email_settings(self) -> Settings:
        if self.email_provider == "smtp":
            if not (self.smtp_host and self.email_from):
                raise ValueError("SMTP_HOST and EMAIL_FROM must both be set when EMAIL_PROVIDER=smtp")
            if self.smtp_username and not self.smtp_password.get_secret_value():
                raise ValueError("SMTP_PASSWORD must be set when SMTP_USERNAME is set")
        return self


@lru_cache
def get_settings() -> Settings:
    app_env = os.getenv("APP_ENV", "dev")
    files = [env_file_for(app_env)]
    if app_env in ("dev", "test"):
        files.append(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env.local")
        )  # untracked overrides
    return Settings(_env_file=files)  # type: ignore[call-arg]


def reset_settings_cache() -> None:
    get_settings.cache_clear()
