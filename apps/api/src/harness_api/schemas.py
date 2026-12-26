"""Shapes that only the HTTP API has. The rest come from the harness package."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Self
from zoneinfo import ZoneInfo

from harness.domain import RUPEES, Quality
from harness.market import Bar, DataMeta, Instrument
from harness.money import Rupees
from harness.paper import OrderTicket, OrderView, TradingState
from harness.research import BacktestMetrics, BacktestReport, BacktestSpec
from harness.risk import RiskLimits
from harness.tools import ConnectorStatus, Effect, Health, ToolResult
from harness_analysis.leads import Lead, Source
from harness_research.mapping import LinkedEvent
from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    SecretStr,
    StrictBool,
    StringConstraints,
    field_validator,
    model_validator,
)

from harness_api.billing.plans import Meter, PlanKey
from harness_api.context import Role, Step
from harness_api.errors import ErrorCode
from harness_api.worldmonitor.normalise import Event


class ErrorDetail(BaseModel):
    code: ErrorCode
    message: str


class ErrorBody(BaseModel):
    error: ErrorDetail


class Alive(BaseModel):
    status: Literal["ok"]


class ReadyChecks(BaseModel):
    database: Literal["ok", "down"]
    redis: Literal["ok", "down", "not_configured"]
    books: Literal["ok", "pending", "differences", "unreadable", "unknown"]
    accounts: Literal["ok", "pending", "differences", "unreadable", "unknown"] = Field(
        description="The worst of the books of every other organisation. Ok when there is none."
    )


class Ready(BaseModel):
    status: Literal["ok", "degraded"]
    checks: ReadyChecks
    detail: str | None = None


class ChatMode(BaseModel):
    mode: Literal["gemini", "commands"]
    model: str | None


class TradingView(BaseModel):
    state: TradingState
    reason: str | None
    books: Literal["ok", "pending", "differences", "unreadable", "unknown"]
    differences: list[str]


class ServiceView(ConnectorStatus):
    setup: str | None = Field(description="How to switch it on or repair it. Null unless an admin.")


class ServicesView(BaseModel):
    services: list[ServiceView]
    chat: ChatMode
    live_trading: Literal[False]
    trading: TradingView


class StatusPart(BaseModel):
    key: str
    title: str
    state: Literal["ok", "limited", "down", "off"] = Field(
        description="`off`: nobody switched it on, which is no fault."
    )
    detail: str


class DataFreshness(BaseModel):
    key: Literal["daily", "live", "forecasts", "news"]
    title: str
    state: Literal["ok", "late", "sample", "none"] = Field(
        description="`sample`: made up. `none`: there is none yet."
    )
    as_of: date | None = Field(default=None, description="The trading day it is about.")
    at: datetime | None = Field(default=None, description="When the newest one was made.")
    detail: str


class StatusView(BaseModel):
    overall: Literal["ok", "limited", "problems", "down"]
    checked_at: datetime
    parts: list[StatusPart]
    data: list[DataFreshness]


GuideKey = Literal[
    "admin",
    "company",
    "admins_two_step",
    "people",
    "limits",
    "prices",
    "model",
    "two_step",
    "watchlist",
    "question",
    "backtest",
    "order",
]


class GuideStep(BaseModel):
    key: GuideKey
    done: bool = Field(description="From the app's own data. Nobody ticks it.")


class GuideView(BaseModel):
    hidden: bool = Field(description="This person closed the guide.")
    workspace: list[GuideStep] = Field(description="Setting up the workspace. Empty unless admin.")
    you: list[GuideStep] = Field(description="Only what this person's role may do.")


class OrganisationView(BaseModel):
    """The organisation of whoever asks."""

    slug: str = Field(description="The end of its sign-in address, `/o/<slug>`.")
    name: str


class SessionView(BaseModel):
    required: bool
    authenticated: bool = Field(description="Also true while `next` still has to be done.")
    role: Role | None = Field(description="Null while `next` still has to be done.")
    name: str | None = Field(description="Null for the owner and for scripts.")
    organisation: OrganisationView | None = Field(
        default=None, description="Where this person belongs. Null for scripts."
    )
    operator: bool = Field(default=False, description="May manage the organisations.")
    company: bool = Field(default=False, description="Signed in with the company's provider.")
    next: Step | None = Field(
        default=None,
        description="What this person does first. Until then every other call is refused.",
    )
    setup: Literal["open", "closed"] | None = Field(
        default=None,
        description="There is no user yet. `open`: whoever asks may make the first admin, with "
        "`POST /users`. `closed`: not from this computer.",
    )
    # Seconds and not times, since the clock of the computer that asks may be off.
    seconds_left: int | None = Field(
        default=None, description="Until the session ends, used or not."
    )
    idle_seconds_left: int | None = Field(
        default=None, description="Until it ends if nobody touches the screen before then."
    )


class UserView(BaseModel):
    name: str
    role: Role
    created_at: datetime
    disabled: bool
    must_change_password: bool = Field(description="Has a temporary password and hasn't used it.")
    two_step: bool
    last_login_at: datetime | None
    sessions: int = Field(description="Open sessions now.")
    email: str | None = Field(default=None, description="For links, notices and company sign-in.")


class UserList(BaseModel):
    users: list[UserView]


class SignInWays(BaseModel):
    """What a sign-in address offers besides a name and a password."""

    forgot_password: bool = Field(description="The server sends e-mail, so it can send a link.")
    company: str | None = Field(description="The button is `Sign in with <this>`. Null: none.")


class CompanyAddress(BaseModel):
    url: str = Field(description="Send the browser there. It comes back to `/o/<slug>/company`.")


class SecondStep(BaseModel):
    """The password was right. Send the code to `POST /session/code` within five minutes."""

    next: Literal["code"]


class AccountView(BaseModel):
    kind: Literal["user", "owner", "local"] = Field(
        description="`owner` signs in with the password from the server's settings, and `local` is "
        "this computer while no sign-in is set up. Neither has a password or an app to change here."
    )
    name: str | None
    role: Role | None
    created_at: datetime | None
    password_set_at: datetime | None
    two_step: bool
    two_step_required: bool = Field(description="The server's settings ask for it.")
    recovery_codes_left: int
    email: str | None = Field(default=None, description="An admin can change it.")


class OwnSession(BaseModel):
    id: str
    created_at: datetime
    last_seen_at: datetime
    ends_at: datetime
    client: str | None = Field(description="The address it was opened from.")
    agent: str | None = Field(description="What the browser says it is. Anyone can write this.")
    current: bool


class OwnSessionList(BaseModel):
    sessions: list[OwnSession]


class EndedSessions(BaseModel):
    ended: int


class TwoStepSetup(BaseModel):
    secret: str = Field(description="For typing into the app by hand.")
    uri: str = Field(description="For the QR code.")


class RecoveryCodes(BaseModel):
    recovery_codes: list[str] = Field(description="Shown this once. Each works one time.")


class PermissionView(BaseModel):
    key: str
    area: str
    label: str
    roles: list[Role] = Field(description="Who may do it.")
    recent_login: bool = Field(description="Also needs a sign-in from the last few minutes.")


class PermissionList(BaseModel):
    permissions: list[PermissionView]


class ToolView(BaseModel):
    name: str
    description: str
    effect: Effect
    connector: str
    input_schema: dict[str, Any]


class ToolList(BaseModel):
    tools: list[ToolView]


class InstrumentList(BaseModel):
    instruments: list[Instrument]
    meta: DataMeta


class ListingView(BaseModel):
    """One share on one exchange, as the exchange's list names it."""

    symbol: str
    name: str
    exchange: Literal["NSE", "BSE", "NYSE", "NASDAQ"]
    isin: str | None
    scrip_code: str | None
    status: Literal["listed", "delisted"]
    has_prices: bool = Field(description="Whether real prices of it are stored.")
    last_price_date: date | None


class ListingDirectory(BaseModel):
    """Where the list of shares comes from."""

    source: str | None
    """None until a list was synced."""
    as_of: date | None
    count: int
    synthetic: bool


class ListingSearch(BaseModel):
    results: list[ListingView]
    directory: ListingDirectory


class ListingLookup(BaseModel):
    listings: list[ListingView]
    invented: list[str]
    """Those asked for that are made-up demo companies, while the prices are real."""
    directory: ListingDirectory


Interval = Literal["1m", "5m", "15m", "1h"]


class IntradayBar(BaseModel):
    time: datetime
    """When the period opens, in UTC."""
    open: float
    high: float
    low: float
    close: float
    volume: int


class BarSeries(BaseModel):
    symbol: str
    interval: Literal["1d", Interval]
    bars: list[Bar] | list[IntradayBar]
    """``Bar`` for ``1d``, else ``IntradayBar``."""
    currency: str = Field(default=RUPEES, description="Of the prices.")
    meta: DataMeta
    label: str | None = None
    """Said on the chart. Set when the bars are not the stored ones, such as Yahoo's."""


class LiveQuote(BaseModel):
    symbol: str
    last: float
    open: float
    high: float
    low: float
    prev_close: float
    volume: int
    time: datetime
    quality: Quality


class QuoteBatch(BaseModel):
    quotes: list[LiveQuote]
    meta: DataMeta


class CompanyAnnouncement(BaseModel):
    """The text is the company's own, so it is untrusted."""

    date: date
    category: str
    subject: str
    attachment: str | None


class AnnouncementsMeta(BaseModel):
    source: str
    as_of: datetime
    synthetic: bool
    rejected: int
    issues: list[str]
    loaded: bool = Field(description="False when nothing is loaded, so the list is empty.")


class AnnouncementList(BaseModel):
    symbol: str
    announcements: list[CompanyAnnouncement]
    meta: AnnouncementsMeta


class FeedAnnouncement(CompanyAnnouncement):
    symbol: str


class AnnouncementFeed(BaseModel):
    """What several companies told NSE, newest first. ``more`` says that older ones are left out."""

    announcements: list[FeedAnnouncement]
    more: bool
    meta: AnnouncementsMeta


class TimelineItem(BaseModel):
    """One thing that happened to a stock. All but a price move is untrusted text."""

    id: str = Field(description="The same at every read, so an item can be told from a new one.")
    kind: Literal["announcement", "news", "price_move"]
    date: date
    """The day in India."""
    time: datetime | None = Field(description="In UTC. Null when the source gives only the day.")
    title: str
    detail: str | None = Field(
        description="The company's category, or why a rule links the headline to the stock."
    )
    source: str
    url: str | None = Field(description="Only where the source gave one.")
    synthetic: bool = Field(description="This item is made up.")


class TimelineMeta(BaseModel):
    as_of: datetime
    days: int = Field(description="How far back it goes.")
    large_move_pct: float = Field(description="From one close to the next, up or down.")
    synthetic: bool
    issues: list[str]


class StockTimeline(BaseModel):
    """Announcements, linked news and large price moves of one stock, newest first."""

    symbol: str
    items: list[TimelineItem]
    more: bool = Field(description="Older ones were left out.")
    meta: TimelineMeta


class EventsMeta(BaseModel):
    source: str
    as_of: str | None
    health: Health
    detail: str
    synthetic: bool = Field(
        description="The events are made up. Only while no news service is connected."
    )


class EventImpactView(BaseModel):
    symbol: str
    direction: Literal["up", "down", "unclear"]
    strength: Literal["low", "medium", "high"]
    reason: str = Field(description="May quote the title, so it is untrusted text.")
    rule_id: str
    source_url: str | None = Field(description="Where the rule comes from.")


class StoredEvent(Event):
    """An event with the stocks it bears on. An explanation, not a forecast."""

    available_at: datetime = Field(description="When this app first had it.")
    impacts: list[EventImpactView] = Field(
        description="At most 8, the strongest first. With symbols or a sector, only those."
    )
    linked_stocks: int = Field(description="How many stocks there are, also past the 8.")


class EventList(BaseModel):
    events: list[StoredEvent]
    meta: EventsMeta


class EventImpactsMeta(BaseModel):
    source: str
    as_of: str | None
    synthetic: bool = Field(description="The headlines are made up.")
    stocks_synthetic: bool = Field(description="The companies that have prices here are made up.")
    detail: str


class EventImpactList(BaseModel):
    events: list[LinkedEvent]
    note: str
    meta: EventImpactsMeta


class BacktestRequest(BacktestSpec):
    """A strategy is chosen by name and version. The API runs no code that a caller sends."""

    strategy_version: int | None = Field(
        default=None, ge=1, description="Leave empty for the newest."
    )
    force: bool = Field(default=False, description="Run it again, although a report exists.")


class BacktestProgress(BaseModel):
    done: int
    total: int  # sessions


class BacktestJob(BaseModel):
    id: str
    created_at: datetime
    state: Literal["queued", "running", "done", "failed", "canceled"]
    strategy: str
    progress: BacktestProgress
    cancel_requested: bool
    error: str | None


class BacktestRun(BacktestJob):
    report: BacktestReport | None  # once the state is done


class BacktestRunSummary(BaseModel):
    id: str
    created_at: datetime
    strategy: str
    engine: Literal["quick", "paper"] = Field(
        description="paper applied the risk limits of the paper account, quick is an estimate "
        "without them. Their returns differ for the same strategy."
    )
    metrics: BacktestMetrics
    synthetic: bool


class BacktestRunList(BaseModel):
    runs: list[BacktestRunSummary]
    jobs: list[BacktestJob]


class CalibrationGroup(BaseModel):
    """The forecasts whose chance lay from ``low`` up to ``high``, and what followed them."""

    low: float
    high: float
    forecasts: int
    mean_probability: float
    gain_share: float = Field(description="How often a gain followed.")
    gain_low: float = Field(description="95% range of gain_share.")
    gain_high: float


class TrackRecord(BaseModel):
    """What happened after a model's forecasts, also those that the ranking left out."""

    finished: int = Field(description="Forecasts made in time whose result is known.")
    right: int = Field(
        description="A gain followed a chance of 50% or more, or none followed a lower one."
    )
    right_share: float | None
    gain_share: float | None = Field(description="How often a gain followed at all.")
    sessions: int = Field(description="Different days on which the finished forecasts ended.")
    since: date | None
    needed: int
    enough: bool = Field(description="False: the track record is too short to judge the model.")
    waiting: int
    without_result: int = Field(description="Ended, but nobody could trade or a price is missing.")
    late: int = Field(description="Made after the next open. Not counted anywhere else.")
    calibration: list[CalibrationGroup]


class ModelTest(BaseModel):
    """What the model did on past sessions that it was not trained on, before its first forecast."""

    sessions: int
    net_per_period: float | None = Field(
        description="What its picks made on average over one horizon, after costs."
    )
    low: float | None = Field(description="The low end of that average, with 90% confidence.")
    high: float | None
    failed_checks: int = Field(description="Of those that it must all pass to be approved.")


class ForecastModel(BaseModel):
    id: str
    stage: Literal["candidate", "shadow", "active", "retired"]
    approved: bool = Field(description="It passed every check of its test report.")
    trained_until: date
    synthetic: bool
    test: ModelTest | None = Field(description="Null when its results were not kept.")
    track_record: TrackRecord


class ForecastReason(BaseModel):
    """One input that weighed in the chance of a gain. It explains the model, not the market."""

    measure: str = Field(description="What the input measures, in plain words.")
    effect: Literal["raised", "lowered"] = Field(description="What it did to the chance.")


class ForecastView(BaseModel):
    """Chances and returns are fractions: 0.05 is 5%."""

    id: str
    symbol: str
    model_id: str
    model_retired: bool
    horizon: int = Field(description="Trading sessions.")
    as_of: date = Field(description="The last session whose prices were used.")
    target_day: date
    made_at: datetime
    late: bool = Field(description="Made after the next open, so it is not a live forecast.")
    probability: float = Field(description="Chance of a gain, before costs.")
    probability_target: float
    probability_loss: float
    target: float = Field(description="The gain that counts as touched.")
    loss: float = Field(description="The fall that counts as touched, as a positive number.")
    expected_return: float
    round_trip_cost: float
    net_expected_return: float
    reasons: list[ForecastReason] | None = Field(
        description="The inputs that weighed most, strongest first. Empty when the model gives "
        "every stock the same chance. Null on a forecast that didn't keep them."
    )
    breaks_at: float = Field(
        description="The price that would prove it wrong: as far the other way as `loss`, from the "
        "close that it starts from."
    )
    watched: bool = Field(
        description="Whether the app checks live prices against `breaks_at` and sends a message."
    )
    left_out: str | None = Field(description="The limit that kept it out of the ranking.")
    result: Literal["waiting", "right", "wrong", "none"]
    actual_return: float | None
    synthetic: bool


class NoForecastView(BaseModel):
    """The model looked at the stock and gave no forecast."""

    model_id: str
    horizon: int
    as_of: date
    made_at: datetime
    reason: str


class StockForecasts(BaseModel):
    """The newest answer for each horizon."""

    symbol: str
    forecasts: list[ForecastView]
    without: list[NoForecastView]
    models: list[ForecastModel]
    synthetic: bool


class ForecastHistory(BaseModel):
    """Newest first."""

    symbol: str
    horizon: int
    forecasts: list[ForecastView]
    models: list[ForecastModel]
    synthetic: bool


class RankedForecast(BaseModel):
    rank: int
    score: float
    forecast: ForecastView


class ForecastRankings(BaseModel):
    """Either list may be empty: no stock passed the limits."""

    horizon: int
    as_of: date | None
    model: ForecastModel | None
    held_back: bool = Field(description="The model is not in use, so nothing is ranked.")
    bearish_tested: bool = Field(
        description="False: the bearish list is left out, unless experimental models are allowed."
    )
    bullish: list[RankedForecast]
    bearish: list[RankedForecast]
    nearest: list[ForecastView] = Field(
        description="Stocks that a limit removed, highest return after costs first. Not a ranking."
    )
    considered: int
    left_out: dict[str, int] = Field(description="How many stocks each limit removed.")
    without_forecast: int
    synthetic: bool


class AuditOrder(BaseModel):
    """An order that an audit entry is about. ``id`` is null while it is only a draft."""

    id: str | None
    symbol: str
    side: Literal["BUY", "SELL"]
    quantity: int


class AuditUserChange(BaseModel):
    """What was done to a user. A role is null on the side where there is none, or no change."""

    role_before: str | None
    role_after: str | None
    done: list[
        Literal["turned_off", "turned_on", "new_password", "temporary_password", "new_email"]
    ]


class AuditEntry(BaseModel):
    seq: int
    at: datetime
    actor: str
    action: str
    reason: str | None
    limits_version: int | None
    trace_id: str | None
    orders: list[AuditOrder] = Field(
        description="What it is about. Empty for a draft, unless an admin asks: it is its owner's."
    )
    user: str | None = Field(
        description="Whose account or sign-in it is about. Null for the owner and for the rest."
    )
    user_change: AuditUserChange | None = Field(
        description="Only for an admin, and only when a user was added, changed or removed."
    )
    integration: str | None = Field(
        description="The title of the integration that was turned on or off or got new settings."
    )


class AuditPage(BaseModel):
    """Newest first. ``next`` is the ``before`` of the following page, or null at the end."""

    entries: list[AuditEntry]
    next: int | None


class ChatToolCall(BaseModel):
    call_id: str
    name: str
    arguments: dict[str, Any]
    ok: bool
    result: ToolResult | None = None
    error: str | None = None


class ChatAttachment(BaseModel):
    id: str
    name: str
    media_type: str
    size: int


class ChatMessage(BaseModel):
    id: str
    role: Literal["user", "assistant"]
    content: str
    tool_calls: list[ChatToolCall]
    created_at: datetime
    attachments: list[ChatAttachment]


class ConversationSummary(BaseModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationList(BaseModel):
    conversations: list[ConversationSummary]


class ConversationView(BaseModel):
    id: str
    title: str
    messages: list[ChatMessage]


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ToolRunRequest(_Body):
    arguments: dict[str, Any] = Field(default_factory=dict)


def _user_name(value: object) -> object:
    return value.strip().lower() if isinstance(value, str) else value


UserName = Annotated[
    str,
    BeforeValidator(_user_name),
    Field(pattern=r"^[a-z0-9][a-z0-9._-]*$", max_length=32),
]


def _long_enough(value: SecretStr) -> SecretStr:
    if len(value.get_secret_value()) < 12:
        raise ValueError("a password needs at least 12 characters")
    return value


EMAIL = r"^[a-z0-9._%+'-]{1,64}@[a-z0-9-]+(\.[a-z0-9-]+)+$"
Email = Annotated[str, BeforeValidator(_user_name), Field(pattern=EMAIL, max_length=254)]

NewPassword = Annotated[SecretStr, Field(max_length=1024), AfterValidator(_long_enough)]


class LoginRequest(_Body):
    # Any text, so that a wrong name gets the same answer as a wrong password.
    name: Annotated[str, BeforeValidator(_user_name)] | None = Field(default=None, max_length=200)
    password: SecretStr = Field(min_length=1, max_length=1024)
    organisation: str | None = Field(
        default=None,
        max_length=64,
        description="From its sign-in address, `/o/<organisation>`. Without one, the first.",
    )


class ForgotRequest(_Body):
    who: Annotated[str, BeforeValidator(_user_name), Field(min_length=1, max_length=254)] = Field(
        description="A name or an e-mail address. The answer never says whether there is one."
    )
    organisation: str | None = Field(default=None, max_length=64)


class CompanyStartRequest(_Body):
    organisation: str | None = Field(default=None, max_length=64)
    again: bool = Field(
        default=False, description="Prove who you are now, for what needs a recent sign-in."
    )


class CompanyFinishRequest(_Body):
    """What the provider added to the address, as it is."""

    organisation: str = Field(max_length=64, description="From `/o/<slug>/company`.")
    code: SecretStr = Field(min_length=1, max_length=4096)
    state: SecretStr = Field(min_length=1, max_length=200)
    iss: str | None = Field(default=None, max_length=255)


Domain = Annotated[
    str,
    BeforeValidator(_user_name),
    Field(pattern=r"^[a-z0-9-]+(\.[a-z0-9-]+)+$", max_length=190),
]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]


class CompanyLoginRequest(_Body):
    issuer: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)
    ] = Field(description="Its address, `https://...`, as its own settings give it.")
    client_id: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)
    ]
    client_secret: SecretStr | None = Field(
        default=None,
        min_length=1,
        max_length=1024,
        description="Left out, the saved one stays. It never comes back.",
    )
    label: ShortText = "your company"
    domains: list[Domain] = Field(
        default_factory=list, max_length=20, description="Of the e-mail addresses. Empty: any."
    )
    new_role: Literal["viewer", "trader"] | None = Field(
        default=None, description="Of someone without an account. Null: they can't get in."
    )
    enabled: bool = True


class CompanyLoginSettings(BaseModel):
    issuer: str
    client_id: str
    has_secret: bool
    label: str
    domains: list[str]
    new_role: Role | None
    enabled: bool
    changed_at: datetime


class CompanyLoginView(BaseModel):
    available: bool = Field(description="Whether whoever runs the server allows it.")
    redirect_uri: str | None = Field(description="To enter at the provider, exactly like this.")
    settings: CompanyLoginSettings | None


class CompanySettingsRequest(_Body):
    country: str = Field(max_length=2, description="ISO 3166 code of two letters.")
    home_market: str = Field(max_length=16, description="The code of a market, such as NSE.")
    currency: str = Field(max_length=3, description="ISO 4217 code of three letters.")
    time_zone: str = Field(max_length=64, description="Such as Asia/Kolkata.")


class MarketChoice(BaseModel):
    code: str
    name: str
    country: str
    currency: str
    time_zone: str


class CompanySettingsView(BaseModel):
    """The defaults of everyone in the caller's organisation."""

    country: str
    home_market: str
    currency: str
    time_zone: str
    currency_locked: str | None = Field(description="Why the currency can't change, if it can't.")
    markets: list[MarketChoice] = Field(description="Those that are open. Nothing else is taken.")


class UsSharesView(BaseModel):
    """Whether the caller's organisation practises with made-up US shares too."""

    on: bool
    available: bool = Field(description="False: they are not there, whatever `on` says.")
    why_not: str | None = Field(description="Why they aren't available, if they aren't.")


class UsSharesRequest(_Body):
    on: StrictBool


MarketState = Literal["open", "closed", "unknown"]


class MarketNow(BaseModel):
    """A market that the caller's organisation has, as it is now."""

    code: str = Field(
        description="The part of a symbol before the colon. NSE symbols leave it out."
    )
    name: str
    country: str
    currency: str = Field(description="Of every price in this market.")
    time_zone: str
    state: MarketState = Field(description="unknown: there is no holiday list for this year.")
    holiday: str | None = Field(description="Its name, when today is one there.")
    closes_at: datetime | None = Field(description="While it is open.")
    opens_at: datetime | None = Field(
        description="The next opening, also while it is open now. Null when that isn't known."
    )
    sample: bool = Field(description="Its prices here are made up.")


class MarketsNow(BaseModel):
    markets: list[MarketNow]


class PaperAccountsView(BaseModel):
    """How the caller's organisation practises."""

    own_accounts: bool = Field(description="Each trader has an account. If not, all share one.")
    max_at_stake: Rupees = Field(
        description="INR that all accounts together may hold, waiting buys included. "
        "Checked while traders have accounts of their own."
    )
    max_day_loss: Rupees = Field(
        description="INR that all accounts together may lose in a session. Then no buy is taken."
    )


_CompanyLimit = Annotated[Rupees, Field(gt=0, le=1_000_000_000_000, decimal_places=2)]


class PaperAccountsRequest(_Body):
    own_accounts: bool
    max_at_stake: _CompanyLimit
    max_day_loss: _CompanyLimit

    @field_validator("max_at_stake", "max_day_loss", mode="before")
    @classmethod
    def _not_a_bool(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("must be a number")
        return value


class CodeRequest(_Body):
    code: SecretStr = Field(min_length=6, max_length=40)


class PasswordChangeRequest(_Body):
    current: SecretStr = Field(min_length=1, max_length=1024)
    new: NewPassword


class NewUserRequest(_Body):
    name: UserName
    role: Role
    password: NewPassword
    temporary: bool = Field(
        default=True, description="They must choose a password of their own at the first sign-in."
    )
    email: Email | None = None


class InviteRequest(_Body):
    role: Role
    email: Email | None = Field(
        default=None, description="Of the new person. The link goes there if the server sends mail."
    )


Secret = Annotated[SecretStr, Field(min_length=20, max_length=100)]


ChannelName = Literal["email", "webhook", "telegram"]


class AlertTargetView(BaseModel):
    channel: ChannelName
    available: bool = Field(description="Whether this server can send there at all.")
    set: bool
    enabled: bool
    confirmed: bool = Field(description="An e-mail address counts once its code came back.")
    shown: str | None = Field(description="The address, host or chat. Never a secret.")


class AlertTargetList(BaseModel):
    targets: list[AlertTargetView]


class NewSigningKey(AlertTargetList):
    signing_key: str = Field(description="Signs each message. It can't be shown again.")


class EmailTargetRequest(_Body):
    address: str = Field(min_length=3, max_length=254)


class EmailCodeRequest(_Body):
    code: str = Field(min_length=1, max_length=40)


class WebhookTargetRequest(_Body):
    url: SecretStr = Field(max_length=2000, description="https:// and on the public internet.")


class TelegramTargetRequest(_Body):
    bot_token: SecretStr = Field(max_length=200)
    chat_id: str = Field(max_length=70)


class TargetSwitchRequest(_Body):
    enabled: bool


class LinkRequest(_Body):
    secret: Secret = Field(description="What stands after `#` in the link.")


class JoinRequest(LinkRequest):
    name: UserName | None = Field(default=None, description="Not for a new password.")
    password: NewPassword


class NewLink(BaseModel):
    """Shown once. The app keeps only a hash of `secret`."""

    id: str
    secret: str | None = Field(
        description="The web app puts it after `#` in `/join`. Null when it went by e-mail."
    )
    expires_at: datetime
    sent_to: str | None = Field(default=None, description="Where it went by e-mail.")
    mail_failed: bool = Field(
        default=False, description="The e-mail couldn't be sent, so pass the link on yourself."
    )


class InvitationView(BaseModel):
    id: str
    role: Role | None = Field(description="Of the new person. Null for a new password.")
    user: str | None = Field(description="Whose new password it is for. Null for a new person.")
    email: str | None = Field(default=None, description="Of the new person, if it was given.")
    created_at: datetime
    expires_at: datetime


class InvitationList(BaseModel):
    invitations: list[InvitationView]


class OfferView(BaseModel):
    """What a link is for."""

    organisation: OrganisationView
    role: Role | None
    user: str | None


Slug = Annotated[
    str,
    BeforeValidator(_user_name),
    Field(pattern=r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?$", min_length=2, max_length=32),
]
OrganisationName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)
]


class NewCustomerRequest(_Body):
    slug: Slug = Field(description="The end of its sign-in address. It can't change later.")
    name: OrganisationName


class CustomerChangeRequest(_Body):
    name: OrganisationName | None = None
    suspended: bool | None = None
    closed: bool | None = Field(
        default=None, description="The customer left. Suspended too, and may be deleted later."
    )

    @model_validator(mode="after")
    def _something(self) -> Self:
        if self.name is None and self.suspended is None and self.closed is None:
            raise ValueError("give a name, suspended or closed")
        return self


class CustomerView(BaseModel):
    slug: str
    name: str
    created_at: datetime
    suspended: bool
    closed_at: datetime | None = None
    people: int | None = Field(description="How many have an account. Null after a change.")


class CustomerList(BaseModel):
    organisations: list[CustomerView]
    why_no_more: str | None = Field(description="Why another one can't be added, if it can't.")


class PlatformEntry(BaseModel):
    seq: int
    at: datetime
    actor: str
    action: str
    organisation: str | None


class PlatformActivity(BaseModel):
    """Newest first. ``next`` is the ``before`` of the following page, or null at the end."""

    entries: list[PlatformEntry]
    next: int | None


class UserChangeRequest(_Body):
    role: Role | None = None
    password: NewPassword | None = None
    temporary: bool = Field(default=True, description="About the password, if there is one.")
    disabled: bool | None = None
    email: Email | None = Field(default=None, description="Null takes it away. Left out, it stays.")

    @model_validator(mode="after")
    def _something(self) -> Self:
        nothing = self.role is None and self.password is None and self.disabled is None
        if nothing and "email" not in self.model_fields_set:
            raise ValueError("give a role, a password, an e-mail address or disabled")
        return self


class PlaceOrderRequest(OrderTicket):
    """An order from the ticket. The id is needed here, so that a retry can't buy twice."""

    client_order_id: str = Field(
        min_length=1,
        max_length=64,
        description="An id of your own. Sending the same one again returns the first order.",
    )

    @field_validator("client_order_id")
    @classmethod
    def _not_a_drafts(cls, value: str) -> str:
        if value.startswith("draft-"):
            raise ValueError("it can't start with draft-")
        return value


class ModifyOrderRequest(_Body):
    """What to change of a waiting order. What is left out stays as it is."""

    quantity: int | None = Field(
        default=None, ge=1, le=10_000_000, description="Shares in all, with those already filled."
    )
    price: Rupees | None = Field(default=None, gt=0, le=10_000_000, max_digits=24)
    trigger_price: Rupees | None = Field(default=None, gt=0, le=10_000_000, max_digits=24)

    @field_validator("quantity", "price", "trigger_price", mode="before")
    @classmethod
    def _not_a_bool(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("must be a number")
        return value

    @model_validator(mode="after")
    def _something(self) -> Self:
        if self.quantity is None and self.price is None and self.trigger_price is None:
            raise ValueError("give a quantity, a price or a trigger price")
        return self


class ResetAccountRequest(_Body):
    starting_cash: Rupees = Field(
        ge=10_000, le=100_000_000, decimal_places=2, description="INR, from ₹10,000 to ₹10 crore."
    )
    starting_dollars: Rupees | None = Field(
        default=None,
        ge=0,
        le=1_000_000,
        decimal_places=2,
        description="USD beside that, where the organisation has US shares. Left out: 10,000.",
    )
    reason: str = Field(min_length=1, max_length=200)

    @field_validator("starting_cash", "starting_dollars", mode="before")
    @classmethod
    def _not_a_bool(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("must be a number")
        return value

    @field_validator("reason")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("give a reason")
        return value.strip()


class OrderList(BaseModel):
    orders: list[OrderView]
    next_cursor: str | None = Field(description="Send it as cursor for older ones. Null at the end")


class LimitsRequest(_Body):
    """The whole set of limits, with the ``version`` they were edited from."""

    limits: RiskLimits
    reason: str = Field(min_length=1, max_length=200)

    @field_validator("reason")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("give a reason")
        return value.strip()

    @field_validator("limits")
    @classmethod
    def _all_of_them(cls, value: RiskLimits) -> RiskLimits:
        # One left out would quietly go back to its default.
        if missing := sorted(set(RiskLimits.model_fields) - value.model_fields_set):
            raise ValueError(f"send every limit; missing: {', '.join(missing)}")
        return value


class DraftView(BaseModel):
    """An order waiting for a person's confirm."""

    id: str
    ticket: OrderTicket
    currency: str = Field(
        default=RUPEES,
        exclude_if=lambda currency: currency == RUPEES,
        description="Of its prices. Left out for INR.",
    )
    estimated_value: Rupees
    estimated_charges: Rupees
    draft_hash: str
    expires_at: datetime


class DraftList(BaseModel):
    """``synthetic``: the estimates come from sample prices."""

    drafts: list[DraftView]
    synthetic: bool


class ConfirmDraftRequest(_Body):
    """``draft_hash`` comes from the draft on the person's screen."""

    draft_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


PlainName = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]{1,40}$")]
GivenName = Annotated[str, Field(min_length=1, max_length=60, pattern=r"^\S([^\p{Cc}]*\S)?$")]
Share = Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)]


class LayoutChart(_Body):
    """How the chart looks. Null keeps what is on the screen."""

    timeframe: Literal["1m", "5m", "15m", "1h", "1d", "1w"] | None
    style: Literal["candles", "line"] | None
    indicators: dict[PlainName, bool] = Field(max_length=50)


class Layout(_Body):
    """A saved screen. It holds no stock, watchlist or order.

    ``panels`` may name one that this version doesn't have: the screen skips it and says so. Raise
    ``version`` when an old reader would get a new layout wrong.
    """

    version: Literal[1]
    name: GivenName
    panels: list[PlainName] = Field(max_length=50)
    sizes: dict[PlainName, dict[PlainName, Share]] = Field(
        max_length=20, description="Percent of a group that each of its parts takes."
    )
    chart: LayoutChart
    sections: dict[PlainName, list[PlainName]] | None = Field(
        default=None,
        description="What stands in each place, in order. Null keeps the places as they are.",
    )

    @field_validator("sections")
    @classmethod
    def _limit_places(cls, value: dict[str, list[str]] | None) -> dict[str, list[str]] | None:
        return value and _few_places(value)

    @field_validator("sizes")
    @classmethod
    def _limit_parts(cls, value: dict[str, dict[str, float]]) -> dict[str, dict[str, float]]:
        return _few_parts(value)


def _few_places(value: dict[str, list[str]]) -> dict[str, list[str]]:
    if len(value) > 20 or any(len(items) > 50 for items in value.values()):
        raise ValueError("there are at most 20 places, with at most 50 items each")
    return value


def _few_parts(value: dict[str, dict[str, float]]) -> dict[str, dict[str, float]]:
    if any(len(parts) > 20 for parts in value.values()):
        raise ValueError("a group has at most 20 parts")
    return value


class LayoutList(BaseModel):
    layouts: list[Layout]


WatchedSymbol = Annotated[str, Field(pattern=r"^([A-Z]{2,8}:)?[A-Z0-9&._-]{1,32}$")]


class WatchlistView(BaseModel):
    """The caller's own. ``symbols`` is null, and ``version`` 0, until one was saved."""

    symbols: list[str] | None
    version: int


class WatchlistRequest(_Body):
    symbols: list[WatchedSymbol] = Field(max_length=500)
    version: int = Field(ge=0, description="The version that was changed. 0 when none was saved.")

    @field_validator("symbols")
    @classmethod
    def _once_each(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(value))


class WorkspaceArrangement(_Body):
    """The sections and their sizes, as in ``Layout``."""

    sections: Annotated[dict[PlainName, list[PlainName]], AfterValidator(_few_places)]
    sizes: Annotated[dict[PlainName, dict[PlainName, Share]], AfterValidator(_few_parts)] = Field(
        max_length=20
    )


class NamedWatchlist(_Body):
    """One beside the first, which ``/preferences/watchlist`` keeps."""

    name: GivenName
    symbols: list[WatchedSymbol] = Field(max_length=100)


class SavedScreen(_Body):
    """Filters and an order for the screener. ``presets`` and ``sort`` are the web app's names."""

    name: GivenName
    exchange: Literal["NSE", "BSE"] | None
    text: str = Field(max_length=80)
    sector: str | None = Field(max_length=80)
    presets: list[PlainName] = Field(max_length=20)
    sort: PlainName
    descending: bool


def _known_zone(value: str) -> str:
    try:
        ZoneInfo(value)
    # OSError: a folder of zones, such as "America".
    except (KeyError, ValueError, OSError):
        raise ValueError("there is no such time zone") from None
    return value


class WorkspaceDisplay(_Body):
    """How a person reads times and numbers. Null takes the value of their company."""

    time_zone: Annotated[str, Field(max_length=64), AfterValidator(_known_zone)] | None = Field(
        default=None, description="Such as Asia/Kolkata."
    )
    numbers: Literal["indian", "western"] | None = Field(
        default=None, description="1,00,000 and 12.4 L, or 100,000 and 1.2 M."
    )
    first_market: Literal["NSE", "BSE"] | None = Field(
        default=None, description="The market that opens first."
    )


class Workspace(_Body):
    """What a person set up. A null or missing part is as the app has it at first."""

    arrangement: WorkspaceArrangement | None
    columns: Annotated[dict[PlainName, list[PlainName]], AfterValidator(_few_places)] = Field(
        description="The columns that a person chose for a table, by the name of the table."
    )
    watchlists: list[NamedWatchlist] = Field(max_length=20)
    screens: list[SavedScreen] = Field(max_length=30)
    display: WorkspaceDisplay | None = None

    @field_validator("watchlists", "screens")
    @classmethod
    def _names_once[Named: (NamedWatchlist, SavedScreen)](cls, value: list[Named]) -> list[Named]:
        if len({item.name.lower() for item in value}) < len(value):
            raise ValueError("two have the same name")
        return value


class WorkspaceView(BaseModel):
    """The caller's own. ``workspace`` is null, and ``version`` 0, until one was saved."""

    workspace: Workspace | None
    version: int


class WorkspaceRequest(_Body):
    workspace: Workspace
    version: int = Field(ge=0, description="The version that was changed. 0 when none was saved.")


class AssistantSettings(_Body):
    """A person's own wishes for the assistant. A limit that is null is the server's own."""

    instructions: str = Field(default="", max_length=4000)
    max_steps: int | None = Field(default=None, ge=1)
    max_tokens: int | None = Field(default=None, ge=1000)


class AssistantSettingsView(AssistantSettings):
    most_steps: int
    most_tokens: int
    model: str | None = Field(description="Null when no AI model is connected.")


class AssistantToolView(BaseModel):
    name: str
    description: str
    effect: Effect
    on: bool


class AssistantToolList(BaseModel):
    tools: list[AssistantToolView]


class AssistantToolSwitch(_Body):
    on: bool


_OneLine = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[^\r\n]+$")]


class AssistantSkill(_Body):
    name: _OneLine = Field(max_length=60)
    description: _OneLine = Field(max_length=200)
    body: str = Field(min_length=1, max_length=4000, description="Markdown.")


class AssistantSkillView(AssistantSkill):
    model_config = ConfigDict(extra="ignore")

    id: str
    updated_at: datetime


class AssistantSkillList(BaseModel):
    skills: list[AssistantSkillView]
    most: int


class AssistantFact(_Body):
    fact: _OneLine = Field(max_length=300)


class AssistantFactView(AssistantFact):
    model_config = ConfigDict(extra="ignore")

    id: str
    created_at: datetime


class AssistantFactList(BaseModel):
    facts: list[AssistantFactView]
    most: int


class KillSwitchRequest(_Body):
    engaged: bool
    reason: str = Field(default="", max_length=200)

    @model_validator(mode="after")
    def _say_why(self) -> Self:
        if not self.engaged and not self.reason.strip():
            raise ValueError("give a reason for allowing trading again")
        return self


class TradingStateRequest(_Body):
    state: TradingState
    reason: str = Field(min_length=1, max_length=200)

    @field_validator("reason")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("give a reason")
        return value.strip()


class RenameConversation(_Body):
    title: str = Field(min_length=1, max_length=120)

    @field_validator("title")
    @classmethod
    def _one_line(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Write a name.")
        return value


class ChatRequest(_Body):
    conversation_id: str | None = Field(default=None, max_length=64)
    message: str = Field(min_length=1, max_length=8000)
    retry: bool = Field(
        default=False,
        description="Answer the last question of this chat again, in place of its first answer.",
    )
    replaces: str | None = Field(
        default=None,
        max_length=8000,
        description="The last question of this chat, to be replaced by this message.",
    )
    attachment_ids: list[Annotated[str, Field(max_length=32)]] = Field(
        default_factory=list, max_length=20, description="Uploaded files that go with it."
    )

    @field_validator("message")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("write something first")
        return value


class PriceGap(BaseModel):
    day: date
    status: Literal["waiting", "missing", "failed"]
    detail: str | None


class RejectedPrice(BaseModel):
    line: int
    symbol: str
    reason: str


class DailySourceStatus(BaseModel):
    """One source of daily files. A session counts from 08:00 IST the next day."""

    source: Literal["sample", "nse", "bse", "announcements"]
    synthetic: bool
    collecting: bool = Field(description="The worker asks for each new day")
    on_screen: bool = Field(description="The app's prices are these")
    last_complete_session: date | None
    expected_session: date | None
    late: bool
    gap_count: int
    gaps: list[PriceGap] = Field(description="Newest first, at most 100")
    rows: int
    rejected_rows: int
    rejected: list[RejectedPrice] = Field(description="At most 50, from the last complete session")
    updated_at: datetime | None
    problem: str | None


class DataStatus(BaseModel):
    sources: list[DailySourceStatus]


class GuideRequest(_Body):
    hidden: bool


class ExportRequest(_Body):
    """Nothing to choose yet."""


class CloseAccountRequest(_Body):
    name: str = Field(max_length=32, description="Your own name, typed to be sure.")


class PlanLimits(BaseModel):
    """The most of each. Null: no limit."""

    seats: int | None
    alerts: int | None
    assistant_messages: int | None
    research_runs: int | None
    backtests: int | None
    ai_cost: int | None = Field(description="By month, in millionths of a US dollar.")


class PlanView(BaseModel):
    key: PlanKey
    name: str
    about: str
    limits: PlanLimits
    price: str | None = Field(description="Null until the owner of the product sets one.")
    trial_days: int | None


class UsageView(BaseModel):
    meter: Meter
    used: int | None = Field(description="Null when it can't be counted here.")
    limit: int | None = Field(description="Null: no limit.")
    own_limit: bool = Field(
        description="An operator set this limit for the customer, in place of the plan's."
    )
    monthly: bool = Field(description="Starts again each month. The others are what is in use now.")


class BillingProviderView(BaseModel):
    name: str
    sample: bool = Field(description="Nothing is charged.")


class BillingView(BaseModel):
    plan: PlanView
    status: Literal["active", "trial", "trial_ended"]
    trial_ends_at: datetime | None
    month: date = Field(description="Its first day. Months are those of India.")
    resets_on: date
    usage: list[UsageView]
    plans: list[PlanView] = Field(description="Empty when this server sells none.")
    provider: BillingProviderView | None


class CustomerPlanRequest(_Body):
    plan: PlanKey | None = Field(default=None, description="Left out: the plan stays.")
    limits: dict[Meter, Annotated[int, Field(ge=0, le=10**12)] | None] | None = Field(
        default=None,
        description="Every limit of this customer's own: it replaces all that were set. Null for "
        "one is no limit, and one that isn't here is the plan's. `ai_cost` is in millionths of a "
        "US dollar.",
    )

    @model_validator(mode="after")
    def _something(self) -> Self:
        if self.plan is None and self.limits is None:
            raise ValueError("give a plan or limits")
        return self


class PlanRequest(_Body):
    plan: PlanKey


class BrokerView(BaseModel):
    id: str
    title: str
    sample: bool = Field(description="A practice broker inside this app, with made-up figures.")
    markets: list[str]
    currencies: list[str]
    notice: str = Field(description="What to read before connecting.")
    state: Literal["not_connected", "waiting", "connected", "login_needed"] = Field(
        description="`login_needed`: connected, but the broker's login for today has ended."
    )
    account_label: str | None
    connected_at: datetime | None
    expires_at: datetime | None = Field(description="When today's login ends.")


class BrokerList(BaseModel):
    brokers: list[BrokerView]


class BrokerLogin(BaseModel):
    state: str = Field(description="Send it back with what the login returns. Works once.")
    login_url: str | None = Field(
        description="The broker's own login page, or null when the app shows the login itself."
    )


class BrokerCallbackRequest(_Body):
    state: str = Field(min_length=1, max_length=200)
    code: str = Field(min_length=1, max_length=1024)


class McpKeyView(BaseModel):
    id: str
    name: str
    created_at: datetime
    expires_at: datetime
    last_used_at: datetime | None


class McpKeyList(BaseModel):
    path: str = Field(description="Where an assistant connects, on the address of this app.")
    keys: list[McpKeyView]


class NewMcpKey(McpKeyView):
    path: str
    key: str = Field(description="Shown this once.")


class McpKeyRequest(_Body):
    name: str = Field(min_length=1, max_length=60, description="Which assistant it is for.")


class GoalRunView(BaseModel):
    id: str
    scheduled: bool = Field(description="By the clock, and not because someone asked for it now.")
    status: Literal["waiting", "running", "done", "failed"]
    error: str | None = Field(description="Why it failed.")
    created_at: datetime
    finished_at: datetime | None


class GoalRunList(BaseModel):
    runs: list[GoalRunView]


class GoalReport(GoalRunView):
    report: str = Field(description="Markdown. Of a failed run, what it had written until then.")
    tool_calls: list[ChatToolCall]


class GoalView(BaseModel):
    id: str
    text: str
    at: str = Field(description="India time, such as `18:00`.")
    weekdays: list[int] = Field(description="0 is Monday. Empty: every day.")
    ends_on: date = Field(description="The last day it runs.")
    created_at: datetime
    state: Literal["active", "paused", "ended"]
    next_run_at: datetime | None
    newest_run: GoalRunView | None


class GoalList(BaseModel):
    goals: list[GoalView]
    most_active: int = Field(description="How many one person can have running at once.")


class GoalRequest(_Body):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]
    at: str = Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$", description="India time.")
    weekdays: list[Annotated[int, Field(ge=0, le=6)]] = Field(
        max_length=7, description="0 is Monday. Empty: every day."
    )
    ends_on: date = Field(description="At most 90 days from today.")


class PauseGoalRequest(_Body):
    paused: bool


class LeadView(Lead):
    symbol: str
    name: str


class LeadsView(BaseModel):
    day: date | None
    """The session the list was picked from, and the date of its prices. Null: nothing saved."""
    synthetic: bool
    recorded_at: datetime | None = None
    unlisted_day: date | None = None
    """A newer session whose prices are in and whose list is not saved, or not yet."""
    leads: list[LeadView] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)


class LeadMessage(BaseModel):
    day: date
    sent: bool = Field(description="The mail server took it. If not, it isn't tried again.")


class LeadMessagesView(BaseModel):
    """Whether the caller gets the evening's leads by e-mail."""

    on: bool
    when_empty: bool = Field(description="A message also on a day without a lead.")
    available: bool = Field(description="There is a mail server, and an address to send to.")
    email: str | None = Field(description="Of the caller's own account. It goes nowhere else.")
    last: LeadMessage | None


class LeadMessagesRequest(_Body):
    on: bool
    when_empty: bool


class LeadResult(BaseModel):
    """One lead, bought at the next open and sold ``horizon`` sessions later, after charges."""

    horizon: int
    status: Literal["open", "done", "no_result"]
    ended_on: date | None = None
    return_pct: float | None = None
    average_pct: float | None = None
    """The average stock of the scan over the same days, after the same charges."""


class LeadRecordRow(BaseModel):
    day: date
    instrument_id: str
    symbol: str
    name: str
    rank: int
    rules: list[str]
    close: Decimal
    invalid_below: Decimal
    broken: bool | None
    """Whether a price went under ``invalid_below``. Null: not worked out."""
    results: list[LeadResult]


LeadRule = Literal["breakout", "announcement"]


class LeadRuleRequest(_Body):
    rule: LeadRule


class LeadWorstRun(BaseModel):
    """The most lead days in a row that did worse than the average stock."""

    first: date
    last: date
    days: int
    difference_pct: float


class LeadRuleResult(BaseModel):
    """All past leads of one rule over one time span. A mean is null when none has finished."""

    horizon: int
    leads: int
    """Finished ones. The means are over these."""
    lead_days: int
    open: int
    without_result: int
    """There was nothing to buy at the next open."""
    stopped: int
    """Did not trade on the last day, so the price before that counts."""
    gained_pct: float | None
    beat_average_pct: float | None
    before_charges_pct: float | None
    mean_return_pct: float | None
    """After charges, like ``mean_average_pct``."""
    mean_average_pct: float | None
    difference_pct: float | None
    error_pct: float | None
    """The plain error of ``difference_pct``. The real one is larger."""
    worst_run: LeadWorstRun | None


class LeadRuleReport(BaseModel):
    source: str
    synthetic: bool
    """Made-up prices prove nothing about a rule."""
    data_version: str
    first: date
    last: date
    days: int
    """Sessions on which the rule was asked."""
    quiet_days: int
    stocks: int
    charges: str
    needed: int
    """Fewer finished leads than this are too few to judge the rule by."""
    results: list[LeadRuleResult]
    cautions: list[str]


class LeadRuleTest(BaseModel):
    id: str
    rule: LeadRule
    state: Literal["queued", "running", "done", "failed"]
    synthetic: bool
    error: str | None = None
    report: LeadRuleReport | None = None


class LeadTotal(BaseModel):
    horizon: int
    finished: int
    open: int
    without_result: int
    beat_average: int
    mean_return_pct: float | None
    mean_average_pct: float | None
    enough: bool


class LeadEvenings(BaseModel):
    """The trading days since the first saved list, and those whose evening saved none."""

    saved: int
    expected: int
    """``saved`` and the missed ones. A day whose list can still be saved is not yet counted."""
    missing: list[date]
    """Newest first. A list is never made later, because it would know how the day went."""


class LeadRecordView(BaseModel):
    synthetic: bool
    needed: int
    """Fewer finished leads than this are too few to judge the rules by."""
    totals: list[LeadTotal]
    rows: list[LeadRecordRow]
    count: int
    """Leads in all, of which ``rows`` is one page."""
    evenings: LeadEvenings


class IdeaPoint(BaseModel):
    """One claim of the research. An AI model may have written it, so it is only text to show."""

    text: str
    opinion: bool
    """The sources don't prove it."""
    synthetic: bool
    """It rests on made-up sample data."""
    sources: list[Source]


class Idea(BaseModel):
    """One of the top leads with what its research found. It is not an order or advice."""

    rank: int
    lead_rank: int
    """Its place in the list of leads."""
    instrument_id: str
    symbol: str
    name: str
    close: Decimal
    invalid_below: Decimal
    reasons: list[str]
    """Of the rule that picked it, as are those in ``against``."""
    against: list[str]
    why_not: str | None = None
    """Why it was not researched. Null: it was."""
    proven_for: int
    proven_against: int
    speaks_for: list[IdeaPoint]
    speaks_against: list[IdeaPoint]
    facts: list[IdeaPoint]
    """What speaks for neither side, or was not judged because there is no AI model."""
    unknown: list[str]
    notes: list[str]
    synthetic: bool


class IdeaBrief(BaseModel):
    day: date
    """The session whose leads these are."""
    synthetic: bool
    made_at: datetime
    analysed: bool
    """An AI model weighed the facts. If not, they are only listed."""
    ideas: list[Idea]


class IdeaBriefView(BaseModel):
    synthetic: bool
    stocks: int
    """How many leads are researched each evening. 0: this server doesn't do it."""
    brief: IdeaBrief | None
    waiting_day: date | None = None
    """A newer list of leads that has no brief, or not yet."""
