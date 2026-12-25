"""Every setting the API reads, in one place. Names are the environment variable names."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from harness_monitoring.notify.settings import Address as EmailAddress
from harness_monitoring.notify.settings import EmailSettings, NotifySettings
from pydantic import Field, SecretStr, ValidationInfo, field_validator, model_validator
from pydantic.fields import FieldInfo
from pydantic_settings import (
    BaseSettings,
    EnvSettingsSource,
    NoDecode,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)


class _NotifySource(PydanticBaseSettingsSource):
    """Hands every ``HARNESS_NOTIFY_*`` name to the package that knows them. First source wins."""

    def __init__(
        self, settings_cls: type[BaseSettings], *sources: PydanticBaseSettingsSource
    ) -> None:
        super().__init__(settings_cls)
        self._sources = [s for s in sources if isinstance(s, EnvSettingsSource)]

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[None, str, bool]:
        return None, field_name, False  # __call__ gives the one field

    def __call__(self) -> dict[str, NotifySettings]:
        found: dict[str, str] = {}
        for source in reversed(self._sources):  # these hold lower-case names and no empty values
            found |= {name.upper(): value for name, value in source.env_vars.items() if value}
        return {"notify": NotifySettings.from_env(found)}


class _IntegrationSource(_NotifySource):
    """Hands over what the integrations ask of ``.env``, so that none of it needs a field here."""

    def __call__(self) -> dict[str, dict[str, SecretStr]]:  # type: ignore[override]  # its field
        from harness_api.integrations.catalogue import catalogue  # its files import settings too

        found: dict[str, SecretStr] = {}
        names = {value.name for spec in catalogue().values() for value in spec.env}
        for source in reversed(self._sources):
            for name in names:
                if value := source.env_vars.get(name.lower()):
                    found[name] = SecretStr(value)
        return {"integration_env": found}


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
    login_attempts_per_name: int = Field(default=10, ge=1)  # from all addresses together
    login_attempts_total: int = Field(default=100, ge=1)
    # Who must use an authenticator app. The others may.
    two_step_required: Literal["nobody", "admins", "everyone"] = "nobody"
    # Who sells the plans. none: this server belongs to one company and nothing is limited.
    # sample: a new organisation starts on a trial, plans can be chosen, and nothing is charged.
    billing_provider: Literal["none", "sample"] = "none"
    # Encrypts where the alerts of each organisation go: webhooks and bot tokens. Without it none
    # can be set up in the app.
    alert_targets_secret: SecretStr | None = None
    # Encrypts the keys and login tokens of people's brokers. Without it only the practice ones
    # connect.
    broker_tokens_secret: SecretStr | None = None
    # Which orders a person may send to their own broker: none, only those to a broker's demo
    # account, or all. A person confirms each one.
    broker_orders: Literal["off", "demo", "live"] = "off"
    # The most that one order in US dollars may be worth. Orders in rupees have the risk limits.
    broker_max_order_usd: Decimal = Field(default=Decimal(1000), gt=0)
    # Encrypts the authenticator secrets in the database. Without it they are kept as they are.
    two_step_secret: SecretStr | None = None
    # Where people open the app, such as https://trade.example.com. It goes in e-mails and to a
    # company's sign-in provider, so it is never taken from a request, which anyone can write.
    public_url: str | None = None
    # E-mail about people's own logins: links to join or for a new password, and notices. The alerts
    # have settings of their own (HARNESS_NOTIFY_EMAIL_*). Always encrypted.
    smtp_host: str | None = None
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_security: Literal["starttls", "tls"] = "starttls"
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_from: EmailAddress | None = None
    # Whether an organisation's admin may connect its own sign-in provider (OpenID Connect).
    company_sign_in: bool = False
    cors_origins: Annotated[list[str], NoDecode] = [
        "http://localhost:3100",
        "http://127.0.0.1:3100",
    ]
    web_dist_dir: Path | None = None
    # Whether an operator may add organisations. Not before an outside test of their isolation.
    more_organisations: bool = False
    # How long the data of a closed organisation is kept before it may be deleted.
    closed_data_days: int = Field(default=90, ge=0)
    code_version: str = Field(default="dev", max_length=64)
    chat_per_minute: int = Field(default=20, ge=1)
    backtests_per_minute: int = Field(default=10, ge=1)
    backtest_workers: int = Field(default=2, ge=1, le=16)
    backtest_timeout_seconds: float = Field(default=120.0, gt=0)  # the quick ones in the chat
    # Of a background run, which a worker does. backtest_workers of them run at once.
    backtest_run_seconds: float = Field(default=1800.0, gt=0)
    backtest_memory_mb: int = Field(default=2048, ge=256)
    backtests_waiting: int = Field(default=20, ge=1)  # waiting and running together
    draft_minutes: float = Field(default=5, gt=0, le=60)
    max_body_bytes: int = Field(default=64 * 1024, ge=1024)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # Where to send traces, such as http://localhost:4318. Without it none are made.
    otel_exporter_otlp_endpoint: str | None = None

    market_provider: Literal["synthetic", "bhavcopy"] = "synthetic"
    # Each stock's tick, lot and price band by date, as InstrumentMaster.to_csv writes them.
    # Used with real prices only. Without it, the account's own limits count.
    instruments_file: Path | None = None
    market_cache_seconds: float = Field(default=60.0, ge=0)
    # Made-up live prices for the real-time analysis, across all stocks. 0 turns them off.
    # Only used with the synthetic market provider. With Redis the market process makes them.
    live_sample_ticks_per_second: float = Field(default=40.0, ge=0, le=5000)
    # Paper orders fill at those prices within seconds, also while the market is shut. Without it,
    # or with real prices, they wait for the next close.
    practice_fills: bool = True

    # Alerts, their messages and the forecast record: one SQLite file, whatever DATABASE_URL says.
    monitoring_db: Path = Path("data/monitoring.db")
    # From HARNESS_NOTIFY_*. Every channel outside the app is off until it is switched on. They are
    # for the first organisation and the server. An admin sets the others' on the Alerts page.
    notify: NotifySettings = NotifySettings()
    # The models, and the input of each forecast. The worker reads and writes here.
    forecast_dir: Path = Path("data/forecasts")
    # With sample prices the worker trains its own models, so that forecasts show with no commands.
    sample_models: bool = True

    # Whose daily prices the worker keeps up to date. nse and bse download the exchange's files.
    daily_prices: Annotated[list[Literal["sample", "nse", "bse"]], NoDecode] = ["sample"]
    market_data_dir: Path = Path("data/market")
    # With MARKET_PROVIDER=bhavcopy, the integration nse_prices is on until an operator changes it.
    market_sync: bool = True
    # Load what companies told NSE each session evening. Off until someone has read NSE's terms.
    announcements_sync: bool = False
    # How many of the evening's leads are researched for each organisation. 0 turns it off.
    # Not set: 3, and 0 where plans are sold, because each run counts in the customer's plan.
    idea_desk_stocks: int | None = Field(default=None, ge=0, le=10)

    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-3.8-flash"
    chat_max_steps: int = Field(default=6, ge=1, le=20)
    # Counted over every model call of one answer. This is what bounds its cost.
    chat_max_tokens: int = Field(default=200_000, ge=1)
    # The longest single reply. With it, a call can be charged before it is made.
    chat_max_output_tokens: int = Field(default=8192, ge=256)
    # What the model costs, in US dollars for a million tokens. The budget of each organisation and
    # the spending limits in Admin count with these. They are assumed ceilings: set the real ones of
    # GEMINI_MODEL.
    ai_input_usd_per_million: float = Field(default=2.0, ge=0)
    ai_output_usd_per_million: float = Field(default=12.0, ge=0)
    chat_tool_timeout_seconds: float = Field(default=30.0, gt=0)
    chat_total_timeout_seconds: float = Field(default=120.0, gt=0)
    chat_history_messages: int = Field(default=20, ge=0, le=200)
    # Files added to a question.
    chat_file_max_bytes: int = Field(default=5 * 1024 * 1024, ge=1024)  # an image or a PDF
    chat_text_file_max_bytes: int = Field(default=200 * 1024, ge=1024)
    chat_message_max_files: int = Field(default=5, ge=1, le=20)
    chat_message_files_bytes: int = Field(default=10 * 1024 * 1024, ge=1)
    chat_person_files_bytes: int = Field(default=100 * 1024 * 1024, ge=1)
    chat_tool_result_chars: int = Field(default=6000, ge=500)

    # Run queued research inside the API. Turn off where a worker process runs it.
    research_in_api: bool = True

    # Where the other processes answer /healthz, /readyz and /metrics.
    health_host: str = "127.0.0.1"
    market_port: int = Field(default=8002, ge=1, le=65535)
    worker_port: int = Field(default=8003, ge=1, le=65535)
    notifier_port: int = Field(default=8004, ge=1, le=65535)

    # The core process, which needs PostgreSQL. It takes commands on this port.
    core_secret: SecretStr | None = None
    # Where the API sends orders, such as http://core:8001. Empty: it writes the account itself.
    core_url: str | None = None
    core_host: str = "127.0.0.1"
    core_port: int = Field(default=8001, ge=1, le=65535)
    # A lease is renewed every third of this.
    core_lease_seconds: float = Field(default=15.0, ge=3, le=60)
    # Its kill switch: the socket that scripts/halt.sh calls, and the HALT file. core/halt.py
    # reads the same variable, with the same default.
    core_run_dir: Path = Path("data/run")

    worldmonitor_url: str | None = None
    worldmonitor_api_key: SecretStr | None = None
    worldmonitor_timeout_seconds: float = Field(default=5.0, gt=0)
    worldmonitor_page_wait_seconds: float = Field(default=2.5, gt=0)
    worldmonitor_cache_seconds: float = Field(default=60.0, ge=0)

    # What the files in integrations/catalogue ask for, by name. Read it with env_value.
    integration_env: dict[str, SecretStr] = {}

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        notify = _NotifySource(settings_cls, env_settings, dotenv_settings)
        integrations = _IntegrationSource(settings_cls, env_settings, dotenv_settings)
        return (
            init_settings,
            notify,
            integrations,
            env_settings,
            dotenv_settings,
            file_secret_settings,
        )

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [part.strip().rstrip("/") for part in value.split(",") if part.strip()]
        return value

    @field_validator("daily_prices", mode="before")
    @classmethod
    def _split_sources(cls, value: object) -> object:
        if isinstance(value, str):
            names = [part.strip().lower() for part in value.split(",") if part.strip()]
            return [] if names == ["none"] else list(dict.fromkeys(names))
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

    @field_validator(
        "core_secret", "two_step_secret", "alert_targets_secret", "broker_tokens_secret"
    )
    @classmethod
    def _hard_to_guess(cls, value: SecretStr | None, info: ValidationInfo) -> SecretStr | None:
        if value is not None and len(value.get_secret_value()) < 32:
            raise ValueError(f"{str(info.field_name).upper()} must have at least 32 characters")
        return value

    @field_validator("web_dist_dir")
    @classmethod
    def _built(cls, value: Path | None) -> Path | None:
        if value is not None and not (value / "index.html").is_file():
            raise ValueError("WEB_DIST_DIR has no index.html. Build the web app first.")
        return None if value is None else value.resolve()

    @field_validator("instruments_file")
    @classmethod
    def _is_there(cls, value: Path | None) -> Path | None:
        if value is not None and not value.is_file():
            raise ValueError("INSTRUMENTS_FILE is not a file")
        return value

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

    @field_validator("public_url")
    @classmethod
    def _whole_origin(cls, value: str | None) -> str | None:
        """Links with a secret go there, so nobody on the way may read them."""
        if value is None:
            return None
        parts = urlsplit(value.rstrip("/"))
        near = parts.hostname in ("localhost", "127.0.0.1", "::1")
        if parts.scheme != "https" and not (near and parts.scheme == "http"):
            raise ValueError("PUBLIC_URL must start with https://")
        if not parts.hostname or "@" in parts.netloc or parts.path or parts.query or parts.fragment:
            raise ValueError("PUBLIC_URL is only the start of the address, without a path")
        return f"{parts.scheme}://{parts.netloc}"

    @model_validator(mode="after")
    def _mail_is_complete(self) -> Self:
        needed = ("smtp_username", "smtp_password", "smtp_from", "public_url")
        missing = [name.upper() for name in needed if getattr(self, name) is None]
        if self.smtp_host is not None and missing:
            raise ValueError(f"SMTP_HOST also needs {', '.join(missing)}")
        return self

    @model_validator(mode="after")
    def _company_sign_in_is_complete(self) -> Self:
        needed = ("public_url", "two_step_secret")  # the second encrypts the client secrets
        missing = [name.upper() for name in needed if getattr(self, name) is None]
        if self.company_sign_in and missing:
            raise ValueError(f"COMPANY_SIGN_IN also needs {', '.join(missing)}")
        return self

    @model_validator(mode="after")
    def _no_wildcard(self) -> Self:
        if "*" in self.cors_origins:
            raise ValueError("CORS_ORIGINS must list exact origins, not *")
        return self

    def env_value(self, name: str) -> str | None:
        """What ``.env`` holds for an integration, by the name in its ``EnvValue``."""
        field = name.lower()
        known = field in type(self).model_fields
        value = getattr(self, field) if known else self.integration_env.get(name)
        if isinstance(value, SecretStr):
            value = value.get_secret_value()
        return str(value) if value else None

    @property
    def idea_desk_runs(self) -> int:
        if self.idea_desk_stocks is not None:
            return self.idea_desk_stocks
        return 3 if self.billing_provider == "none" else 0

    @property
    def alert_mail(self) -> EmailSettings:
        """The mail server for the alerts of all organisations: the one of the alerts if it is on,
        else the one that mails people about their sign-in."""
        if self.notify.email.enabled or self.smtp_host is None:
            return self.notify.email
        return EmailSettings(
            enabled=True,
            host=self.smtp_host,
            port=self.smtp_port,
            security=self.smtp_security,
            username=self.smtp_username,
            password=self.smtp_password,
            from_address=self.smtp_from,
        )

    def secret_values(self) -> list[str]:
        """Strings the logger must never print."""
        from harness_api.integrations.catalogue import catalogue

        keys = {value.name for spec in catalogue().values() for value in spec.env if value.secret}
        secrets = [
            self.harness_password,
            self.harness_api_token,
            self.core_secret,
            self.two_step_secret,
            self.smtp_password,
            self.alert_targets_secret,
            self.broker_tokens_secret,
            self.gemini_api_key,
            self.worldmonitor_api_key,
            self.redis_url,
            self.database_url,
            self.notify.telegram.bot_token,
            self.notify.email.password,
            self.notify.webpush.vapid_private_key,
            self.notify.webhook.url,
            self.notify.webhook.signing_key,
            *(value for name, value in self.integration_env.items() if name in keys),
        ]
        return [s.get_secret_value() for s in secrets if s is not None and s.get_secret_value()]
