"""Application settings (pydantic-settings).

Every variable in `.env.example` is declared here. Every secret is optional with a safe dev default or a mock;
in `staging`/`pilot` the app refuses to start with dev defaults (P0 edge case, SECURITY_RULES §6).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

AppEnv = Literal["local", "ci", "staging", "pilot"]

DEV_JWT_SECRET = "dev-only-insecure-jwt-secret-change-me-0123456789"  # noqa: S105 - documented dev default


class ConfigError(RuntimeError):
    """Raised when configuration is unsafe for the selected environment."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", env_ignore_empty=True
    )

    # --- core ---
    app_env: AppEnv = "local"
    app_base_url: str = "http://localhost:5173"
    api_base_url: str = "http://localhost:8000"
    jwt_secret: SecretStr = SecretStr(DEV_JWT_SECRET)
    app_data_key: SecretStr | None = None
    database_url: str = "postgresql+asyncpg://nour:nour@localhost:5432/nour"
    test_database_url: str = "postgresql+asyncpg://nour:nour@localhost:5433/nour_test"
    allow_sample_content: bool = True
    cors_origins: str = "http://localhost:5173"
    allow_under_24m: bool = False
    dev_otp_code: str = "000000"
    access_token_minutes: int = 15
    refresh_token_days: int = 30
    staff_session_hours: int = 8
    mailpit_host: str = "localhost"
    register_limit_per_hour: int = Field(default=5, ge=1, le=1000)  # [CFG: TL] per IP
    content_dir: str | None = None  # defaults to /content (containers) or <repo>/content
    invite_ttl_days: int = Field(default=7, ge=1, le=30)  # [CFG: TL] FR-HH-02
    notice_period_days: int = Field(default=7, ge=1, le=30)  # [CFG: SUP] removal / deletion cooling-off
    export_limit_per_day: int = Field(default=3, ge=1, le=50)  # [CFG: TL] per household

    @property
    def content_path(self) -> Path:
        if self.content_dir:
            return Path(self.content_dir)
        container = Path("/content")
        if container.is_dir():
            return container
        return Path(__file__).resolve().parents[3] / "content"

    mailpit_port: int = 1025
    # --- AI (all optional; mock used when empty) ---
    gemini_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    openrouter_api_key: SecretStr | None = None
    mistral_api_key: SecretStr | None = None
    github_models_token: SecretStr | None = None
    ollama_base_url: str | None = None
    email_verification: bool = True  # false only for a local demo: no confirmation email, sign-up signs in
    chat_model: Literal["auto", "nour"] = "auto"  # nour = our fine-tuned model joins as a backup, local only
    embedding_model: str = "intfloat/multilingual-e5-small"
    ai_debug_payloads: bool = False
    # --- speech ---
    azure_speech_key: SecretStr | None = None
    azure_speech_region: str | None = None
    google_tts_api_key: SecretStr | None = None
    # --- notifications ---
    email_provider: Literal["console", "mailpit", "brevo", "resend"] = "console"
    email_api_key: SecretStr | None = None
    email_from: str | None = None
    vapid_public_key: str | None = None
    vapid_private_key: SecretStr | None = None
    vapid_subject: str = "mailto:"
    # --- errors ---
    sentry_dsn: SecretStr | None = None
    # --- deployment (P15) ---
    deploy_host: str | None = None
    deploy_user: str | None = None
    deploy_ssh_key_path: str | None = None
    domain_name: str | None = None
    cloudflare_api_token: SecretStr | None = None
    r2_access_key_id: SecretStr | None = None
    r2_secret_access_key: SecretStr | None = None
    r2_bucket: str | None = None
    backup_encryption_passphrase: SecretStr | None = None

    version: str = Field(default="0.1.0")

    @property
    def is_dev(self) -> bool:
        return self.app_env in ("local", "ci")

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @model_validator(mode="after")
    def _refuse_unsafe_production(self) -> Settings:
        if self.is_dev:
            if self.ai_debug_payloads and self.app_env != "local":
                raise ConfigError("AI_DEBUG_PAYLOADS is allowed only in APP_ENV=local")
            return self
        secret = self.jwt_secret.get_secret_value()
        if secret == DEV_JWT_SECRET or len(secret.encode()) < 32:
            raise ConfigError(f"JWT_SECRET must be a strong non-default value in APP_ENV={self.app_env}")
        if self.ai_debug_payloads:
            raise ConfigError("AI_DEBUG_PAYLOADS is allowed only in APP_ENV=local")
        if not self.email_verification:
            raise ConfigError("EMAIL_VERIFICATION can be switched off only in APP_ENV=local or ci")
        if self.chat_model != "auto":
            raise ConfigError("CHAT_MODEL=nour is a local preview: the model has not passed the evaluation")
        if self.app_data_key is None:
            raise ConfigError(f"APP_DATA_KEY is required in APP_ENV={self.app_env}")
        if self.app_env == "pilot" and self.allow_sample_content:
            raise ConfigError("ALLOW_SAMPLE_CONTENT must be false in APP_ENV=pilot")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
