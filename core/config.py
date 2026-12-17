"""Application settings loaded from environment variables and ``.env``."""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings. Every variable is prefixed with ``SIG_``."""

    model_config = SettingsConfigDict(env_prefix="SIG_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://sig:sig@localhost:5432/sig_invest"
    env: str = "dev"
    log_level: str = "INFO"
    # NoDecode: read the raw env value (e.g. "co_manizales,ae_dubai") instead of requiring JSON.
    active_markets: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["co_manizales"])
    http_contact: str = ""
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    llm_provider: str = "rule_based"
    llm_daily_cost_cap_usd: float = Field(default=0.0, ge=0.0)
    # Project chat: "auto" = local Claude Code (owner's subscription) if installed, else the
    # inbox/ assisted mode; "claude_cli", "inbox" or "off" force one. Never a paid API.
    chat_provider: str = "auto"
    chat_claude_bin: str = ""  # path to claude / claude.exe when it is not on PATH
    chat_model: str = ""  # e.g. "opus" or "sonnet"; empty = Claude Code's default
    chat_timeout_s: int = Field(default=300, ge=30, le=1800)

    @field_validator("active_markets", mode="before")
    @classmethod
    def _split_markets(cls, value: Any) -> Any:
        """Accept a comma-separated string (as written in ``.env``) or a list."""
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    """Return the cached settings instance."""
    return Settings()
