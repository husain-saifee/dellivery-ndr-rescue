from __future__ import annotations

import os
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "sqlite:///./ndr_rescue.db"
    tms_base_url: str = "https://d2fx6o52qv8n2b.cloudfront.net"
    tms_default_api_key: str = ""
    tms_rpm_limit: int = 28

    enable_eval_hooks: bool = False
    enable_background_workers: bool = False
    respect_quiet_hours: bool = True
    seed_demo_on_empty: bool = False
    infer_lang_from_city: bool = False
    tms_get_deadline_seconds: float = 10.0
    tms_write_deadline_seconds: float = 20.0
    tms_webhook_secret: str = ""

    # Tier-2 Gemini 3.5 Flash-Lite (MINIMAL) -> gemini-3.1-flash-lite (MINIMAL) fallback -> outage rescue.
    gemini_api_key: str = ""
    google_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_lite_model: str = "gemini-3.1-flash-lite"
    llm_timeout_seconds: float = 10.0
    llm_input_inr_per_1m: float | None = None
    llm_output_inr_per_1m: float | None = None

    whatsapp_utility_fee_inr: float = 0.15
    reminder_delay_seconds: int = 900
    reminder_escalation_delay_seconds: int = 1800
    voice_webhook_url: str = ""
    log_level: str = "INFO"

    @property
    def effective_gemini_api_key(self) -> str:
        return (self.gemini_api_key or self.google_api_key).strip()


_TRACKED_ENV_KEYS = tuple(
    field_name.upper() for field_name in Settings.model_fields.keys()
)


def _capture_env_snapshot() -> dict[str, str | None]:
    return {key: os.environ.get(key) for key in _TRACKED_ENV_KEYS}


settings = Settings()
_env_snapshot = _capture_env_snapshot()


def reload_settings() -> Settings:
    """Reload settings from environment/.env, updating the shared singleton in-place."""
    global _env_snapshot
    fresh = Settings()
    for field_name in Settings.model_fields:
        setattr(settings, field_name, getattr(fresh, field_name))
    _env_snapshot = _capture_env_snapshot()
    return settings


def get_settings() -> Settings:
    """Return current settings, refreshing automatically if tracked env vars changed."""
    current_snapshot = _capture_env_snapshot()
    if current_snapshot != _env_snapshot:
        return reload_settings()
    return settings
