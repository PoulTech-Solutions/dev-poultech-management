import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]  # the backend/ folder


def resolve_path(path: str) -> Path:
    """Relative paths in .env are resolved from the backend/ folder."""
    p = Path(path)
    return p if p.is_absolute() else (BASE_DIR / p).resolve()


def env_file_for(app_env: str) -> Path | None:
    """Pick the settings file for this environment.

    ``.env`` used to be loaded unconditionally, which meant `pytest` silently ran
    the suite - schema drop included - against whatever database the developer had
    configured. ``APP_ENV`` now chooses the file, and a missing per-environment file
    falls back to ``.env`` only for non-test runs.
    """
    override = os.getenv('ENV_FILE')
    if override:
        return resolve_path(override)
    versioned = BASE_DIR / f'.env.{app_env}'
    if versioned.exists():
        return versioned
    default = BASE_DIR / '.env'
    return default if default.exists() and app_env != 'test' else None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=env_file_for(os.getenv('APP_ENV', 'dev')),
        env_file_encoding='utf-8',
        extra='ignore',
        case_sensitive=False,
    )

    app_env: Literal['dev', 'test', 'prod'] = 'dev'
    log_level: str = 'INFO'

    database_url: str
    redis_url: str
    # Empty = use REDIS_URL (hosted Redis usually gives one URL).
    celery_broker_url: str = ''
    celery_result_backend: str = ''

    # Keys come from files (local / Docker secrets) or, on hosts without file mounts
    # such as Railway, from the PEM text itself in JWT_PRIVATE_KEY / JWT_PUBLIC_KEY.
    jwt_private_key_path: str = ''
    jwt_public_key_path: str = ''
    jwt_private_key: str = ''
    jwt_public_key: str = ''
    jwt_key_id: str = 'key-1'
    jwt_issuer: str = 'poultech-auth'
    jwt_audience: str = 'poultech-api'
    access_token_minutes: int = 10
    refresh_token_days: int = 7
    refresh_cookie_name: str = 'poultech_refresh'
    refresh_cookie_samesite: Literal['lax', 'strict', 'none'] = 'lax'
    remember_me_extra_days: int = 23
    default_role_name: str = 'user'
    # Reuse of a rotated refresh token used to be accepted inside this window.
    # It is off by default: rotation is immediate, so a stolen token is caught.
    refresh_grace_seconds: int = 0

    # When false, signup/login/password reset/admin create skip email OTP (local/dev).
    otp_enabled: bool = False
    otp_ttl_seconds: int = 300
    otp_max_attempts: int = 5
    otp_resend_cooldown_seconds: int = 60
    otp_max_sends_per_hour: int = 5
    otp_hmac_secret: str
    # Auth + profile Redis TTL (sess:{sid} and sess:{sid}:p). Keep short so a
    # missed logout drop cannot outlive this window; DB/cache miss rewarms it.
    session_cache_seconds: int = 30

    login_max_failed_attempts: int = 5
    login_lock_minutes: int = 15
    min_password_length: int = 8
    max_password_length: int = 128

    # EMAIL_BACKEND / SMTP_* / SMTP_FROM_NAME / EMAIL_TAGLINE — from `.env` only.
    # Compose must not hard-override these. Local OTP mail is Brevo SMTP.
    # brevo = Brevo HTTPS API, for hosts that block outbound SMTP (Railway Hobby does).
    email_backend: Literal['console', 'smtp', 'brevo'] = 'console'
    brevo_api_key: str = ''
    brevo_api_url: str = 'https://api.brevo.com/v3/smtp/email'
    smtp_host: str = 'localhost'
    smtp_port: int = 587
    smtp_user: str = ''
    smtp_password: str = ''
    smtp_use_tls: bool = True
    smtp_from: str = 'no-reply@poultech.local'
    smtp_from_name: str = 'Poultech Solution'
    email_tagline: str = 'Smart solutions for profitable poultry'

    cors_origins: str = 'http://localhost:5173'
    google_client_id: str = ''
    # Only read X-Forwarded-For when TLS terminates on your own proxy.
    trust_forwarded_for: bool = False

    rate_limit_enabled: bool = True

    necc_egg_price_url: str = 'https://www.e2necc.com/home/eggprice'
    market_default_zone: str = 'Pune'
    market_sync_enabled: bool = True
    market_http_timeout_seconds: int = Field(default=60, ge=5, le=120)
    market_dashboard_cache_seconds: int = Field(default=300, ge=0, le=3600)
    market_sync_months_back: int = Field(default=12, ge=1, le=24)
    market_compare_max_zones: int = Field(default=50, ge=1, le=80)
    geo_pincode_strict: bool = True
    geo_pincode_search_min_digits: int = Field(default=3, ge=1, le=6)
    geo_pincode_search_limit: int = Field(default=15, ge=1, le=30)
    geo_pincode_cache_seconds: int = Field(default=86_400, ge=0, le=604_800)
    # Celery Beat — daily NECC pull (cron in Celery app timezone: Asia/Kolkata).
    market_sync_cron_minute: int = Field(default=0, ge=0, le=59)
    market_sync_cron_hour: str = Field(
        default='2',
        description='Crontab hour (IST). Default 02:00 — full months_back sync; API reads DB only.',
    )
    market_sync_hourly: bool = Field(
        default=True,
        description='Also pull the current month sheet every hour (IST) for today NECC cell.',
    )

    # Filled from otp_hmac_secret when not set; used to encrypt OTPs in transit.
    otp_transport_key: str = ''

    login_otp_expiry_notice: int = Field(default=5, ge=1, le=60)

    razorpay_key_id: str = ''
    razorpay_key_secret: str = ''
    razorpay_webhook_secret: str = ''
    razorpay_mode: Literal['mock', 'test', 'live'] = 'mock'
    billing_gst_rate_bps: int = Field(default=1800, ge=0, le=5000)
    billing_refund_window_days: int = Field(default=7, ge=0, le=90)
    billing_refund_execute_minutes: int = Field(default=120, ge=30, le=10_080)
    billing_allow_admin_self_approve: bool = False
    billing_checkout_ttl_minutes: int = Field(default=30, ge=5, le=120)
    # Phase 1 keeps Farm Mitra open to all; turn on to take it away when a paid plan lapses.
    billing_revoke_access_on_expiry: bool = False
    # Only for a demo server running APP_ENV=prod without real Razorpay keys.
    billing_allow_mock_payments: bool = False

    @field_validator('database_url', mode='before')
    @classmethod
    def _asyncpg_url(cls, v: object) -> object:
        # Hosted Postgres hands out postgres://...?sslmode=require; asyncpg needs
        # postgresql+asyncpg:// and spells the TLS flag `ssl`.
        if not isinstance(v, str):
            return v
        for prefix in ('postgres://', 'postgresql://'):
            if v.startswith(prefix):
                v = 'postgresql+asyncpg://' + v[len(prefix) :]
                break
        return v.replace('sslmode=', 'ssl=')

    @model_validator(mode='after')
    def _finalise(self) -> 'Settings':
        if not self.otp_transport_key:
            self.otp_transport_key = self.otp_hmac_secret
        self.celery_broker_url = self.celery_broker_url or self.redis_url
        self.celery_result_backend = self.celery_result_backend or self.redis_url
        if not (self.jwt_private_key or self.jwt_private_key_path):
            raise ValueError('Set JWT_PRIVATE_KEY (PEM text) or JWT_PRIVATE_KEY_PATH')
        if not (self.jwt_public_key or self.jwt_public_key_path):
            raise ValueError('Set JWT_PUBLIC_KEY (PEM text) or JWT_PUBLIC_KEY_PATH')
        if self.email_backend == 'brevo' and not self.brevo_api_key:
            raise ValueError('EMAIL_BACKEND=brevo needs BREVO_API_KEY')
        if self.app_env == 'prod':
            if self.email_backend == 'console':
                raise ValueError('EMAIL_BACKEND=console is not allowed in prod')
            if len(self.otp_hmac_secret) < 32:
                raise ValueError('OTP_HMAC_SECRET must be at least 32 characters in prod')
            if not self.google_client_id:
                raise ValueError('GOOGLE_CLIENT_ID is required in prod')
            if self.cors_origins == 'http://localhost:5173':
                raise ValueError('CORS_ORIGINS still points at the dev default in prod')
            # Mock payments accept any payment id, so in prod they would hand out paid plans
            # for free. A demo server that really wants it must say so explicitly.
            if self.razorpay_mode == 'mock' and not self.billing_allow_mock_payments:
                raise ValueError(
                    'RAZORPAY_MODE=mock is not allowed in prod; use test/live keys '
                    '(or BILLING_ALLOW_MOCK_PAYMENTS=true for a demo server)'
                )
            if self.razorpay_mode in ('test', 'live') and not (
                self.razorpay_key_id and self.razorpay_key_secret and self.razorpay_webhook_secret
            ):
                raise ValueError(
                    'RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET and RAZORPAY_WEBHOOK_SECRET are required '
                    'when RAZORPAY_MODE is test or live'
                )
        return self

    @property
    def is_prod(self) -> bool:
        return self.app_env == 'prod'

    @property
    def is_test(self) -> bool:
        return self.app_env == 'test'

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(',') if o.strip()]

    @property
    def access_token_seconds(self) -> int:
        return self.access_token_minutes * 60

    @staticmethod
    def _pem(text: str) -> str:
        # Dashboards often store a PEM on one line with literal \n sequences.
        if '\n' not in text and '\\n' in text:
            text = text.replace('\\n', '\n')
        return text.strip() + '\n'

    def read_private_key(self) -> str:
        if self.jwt_private_key:
            return self._pem(self.jwt_private_key)
        return resolve_path(self.jwt_private_key_path).read_text()

    def read_public_key(self) -> str:
        if self.jwt_public_key:
            return self._pem(self.jwt_public_key)
        return resolve_path(self.jwt_public_key_path).read_text()


@lru_cache
def get_settings() -> Settings:
    return Settings()
