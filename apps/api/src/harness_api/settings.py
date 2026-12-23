"""Every setting the API reads, in one place. Names are the environment variable names."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import Field, SecretStr, ValidationInfo, field_validator, model_validator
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

    harness_password: SecretStr | None = None
    harness_api_token: SecretStr | None = None
    # With neither a password nor a token, only this machine may call, unless this is true.
    allow_open_api: bool = False
    # The name of the one computer whose X-Forwarded-For says who is calling. In Docker, the web
    # container. The API's own port is open on the host, so nobody else may claim an address.
    trusted_proxy: str | None = None
    session_hours: float = Field(default=12, gt=0, le=24 * 30)
    session_idle_minutes: float = Field(default=60, gt=0)
    # Changing limits or users, or allowing more trading, needs a login younger than this.
    fresh_login_minutes: float = Field(default=5, gt=0)
    login_attempts_per_client: int = Field(default=5, ge=1)  # in 15 minutes
    login_attempts_total: int = Field(default=100, ge=1)
    cors_origins: Annotated[list[str], NoDecode] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]
    web_dist_dir: Path | None = None
    code_version: str = Field(default="dev", max_length=64)
    chat_per_minute: int = Field(default=20, ge=1)
    backtests_per_minute: int = Field(default=10, ge=1)
    backtest_workers: int = Field(default=2, ge=1, le=16)
    backtest_timeout_seconds: float = Field(default=120.0, gt=0)
    draft_minutes: float = Field(default=5, gt=0, le=60)
    max_body_bytes: int = Field(default=64 * 1024, ge=1024)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # Where to send traces, such as http://localhost:4318. Without it none are made.
    otel_exporter_otlp_endpoint: str | None = None

    market_provider: Literal["synthetic", "bhavcopy"] = "synthetic"
    market_cache_seconds: float = Field(default=60.0, ge=0)
    # Made-up live prices for the real-time analysis, across all stocks. 0 turns them off.
    # Only used with the synthetic market provider. With Redis the market process makes them.
    live_sample_ticks_per_second: float = Field(default=40.0, ge=0, le=5000)

    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-3.8-flash"
    chat_max_steps: int = Field(default=6, ge=1, le=20)
    # Counted over every model call of one answer. This is what bounds its cost.
    chat_max_tokens: int = Field(default=200_000, ge=1)
    chat_tool_timeout_seconds: float = Field(default=30.0, gt=0)
    chat_total_timeout_seconds: float = Field(default=120.0, gt=0)
    chat_history_messages: int = Field(default=20, ge=0, le=200)
    chat_tool_result_chars: int = Field(default=6000, ge=500)

    # Run queued research inside the API. Turn off where a worker process runs it.
    research_in_api: bool = True

    # Where the other processes answer /healthz, /readyz and /metrics.
    health_host: str = "127.0.0.1"
    market_port: int = Field(default=8002, ge=1, le=65535)
    worker_port: int = Field(default=8003, ge=1, le=65535)

    # The core process, which needs PostgreSQL. It takes commands on this port.
    core_secret: SecretStr | None = None
    # Where the API sends orders, such as http://core:8001. Empty: it writes the account itself.
    core_url: str | None = None
    core_host: str = "127.0.0.1"
    core_port: int = Field(default=8001, ge=1, le=65535)
    # A lease is renewed every third of this.
    core_lease_seconds: float = Field(default=15.0, ge=3, le=60)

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

    @field_validator("harness_password")
    @classmethod
    def _long_enough(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and len(value.get_secret_value()) < 12:
            raise ValueError("HARNESS_PASSWORD must have at least 12 characters")
        return value

    @field_validator("core_secret")
    @classmethod
    def _hard_to_guess(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and len(value.get_secret_value()) < 32:
            raise ValueError("CORE_SECRET must have at least 32 characters")
        return value

    @field_validator("web_dist_dir")
    @classmethod
    def _built(cls, value: Path | None) -> Path | None:
        if value is not None and not (value / "index.html").is_file():
            raise ValueError("WEB_DIST_DIR has no index.html. Build the web app first.")
        return None if value is None else value.resolve()

    @field_validator("worldmonitor_url", "otel_exporter_otlp_endpoint", "core_url")
    @classmethod
    def _http_only(cls, value: str | None, info: ValidationInfo) -> str | None:
        if value is None:
            return None
        if not value.startswith(("http://", "https://")):
            raise ValueError(f"{str(info.field_name).upper()} must start with http:// or https://")
        return value.rstrip("/")

    @model_validator(mode="after")
    def _core_needs_its_secret(self) -> Self:
        if self.core_url is not None and self.core_secret is None:
            raise ValueError("CORE_URL needs CORE_SECRET")
        return self

    @model_validator(mode="after")
    def _no_wildcard(self) -> Self:
        if "*" in self.cors_origins:
            raise ValueError("CORS_ORIGINS must list exact origins, not *")
        return self

    def secret_values(self) -> list[str]:
        """Strings the logger must never print."""
        secrets = [
            self.harness_password,
            self.harness_api_token,
            self.core_secret,
            self.gemini_api_key,
            self.worldmonitor_api_key,
            self.redis_url,
            self.database_url,
        ]
        return [s.get_secret_value() for s in secrets if s is not None and s.get_secret_value()]
