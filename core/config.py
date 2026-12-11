"""Application settings loaded from environment variables and ``.env``."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings. Every variable is prefixed with ``SIG_``."""

    model_config = SettingsConfigDict(env_prefix="SIG_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://sig:sig@localhost:5432/sig_invest"
    env: str = "dev"
    log_level: str = "INFO"
    active_markets: list[str] = Field(default_factory=lambda: ["co_manizales"])
    http_contact: str = ""
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    llm_provider: str = "rule_based"
    llm_daily_cost_cap_usd: float = Field(default=0.0, ge=0.0)


@lru_cache
def get_settings() -> Settings:
    """Return the cached settings instance."""
    return Settings()
