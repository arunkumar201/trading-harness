"""Every setting the API reads, in one place. Names are the environment variable names."""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    # env_ignore_empty: compose files pass unset variables as empty strings.
    model_config = SettingsConfigDict(
        env_file=".env", extra="ignore", env_ignore_empty=True, hide_input_in_errors=True
    )

    database_url: SecretStr = SecretStr("sqlite+aiosqlite:///./data/harness.db")
    database_pool_size: int = Field(default=10, ge=1, le=100)
    auto_migrate: bool = True
    redis_url: SecretStr | None = None

    harness_api_token: SecretStr | None = None
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:3100"]
    max_body_bytes: int = Field(default=64 * 1024, ge=1024)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    market_provider: Literal["synthetic", "bhavcopy"] = "synthetic"
    market_cache_seconds: float = Field(default=60.0, ge=0)

    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-3.8-flash"
    chat_max_steps: int = Field(default=6, ge=1, le=20)
    chat_tool_timeout_seconds: float = Field(default=30.0, gt=0)
    chat_total_timeout_seconds: float = Field(default=120.0, gt=0)
    chat_history_messages: int = Field(default=20, ge=0, le=200)
    chat_tool_result_chars: int = Field(default=6000, ge=500)

    worldmonitor_url: str | None = None
    worldmonitor_api_key: SecretStr | None = None
    worldmonitor_timeout_seconds: float = Field(default=8.0, gt=0)
    worldmonitor_page_wait_seconds: float = Field(default=2.5, gt=0)
    worldmonitor_cache_seconds: float = Field(default=60.0, ge=0)

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [part.strip().rstrip("/") for part in value.split(",") if part.strip()]
        return value

    @field_validator("database_url", mode="before")
    @classmethod
    def _async_driver(cls, value: object) -> object:
        """Accept the plain URLs that hosting providers hand out and use the async driver."""
        if isinstance(value, str):
            for prefix in ("postgresql://", "postgres://"):
                if value.startswith(prefix):
                    return "postgresql+asyncpg://" + value.removeprefix(prefix)
            if value.startswith("sqlite://"):
                return "sqlite+aiosqlite://" + value.removeprefix("sqlite://")
        return value

    @field_validator("worldmonitor_url")
    @classmethod
    def _http_only(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not value.startswith(("http://", "https://")):
            raise ValueError("WORLDMONITOR_URL must start with http:// or https://")
        return value.rstrip("/")

    @model_validator(mode="after")
    def _no_wildcard_with_token(self) -> Self:
        if "*" in self.cors_origins:
            raise ValueError("CORS_ORIGINS must list exact origins, not *")
        return self

    def secret_values(self) -> list[str]:
        """Strings the logger must never print."""
        secrets = [
            self.harness_api_token,
            self.gemini_api_key,
            self.worldmonitor_api_key,
            self.redis_url,
            self.database_url,
        ]
        return [s.get_secret_value() for s in secrets if s is not None and s.get_secret_value()]
