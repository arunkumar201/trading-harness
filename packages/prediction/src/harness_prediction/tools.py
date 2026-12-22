"""Read-only prediction tools, shared by the chat agent and the HTTP API.

Every tool reads saved forecasts and model cards. None of them trains, trades or writes, so they
are quick and safe to call at any time.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Annotated, Any, Final, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError

from harness_prediction.ranking import rank
from harness_prediction.registry import (
    MODEL_ID_PATTERN,
    ModelIntegrityError,
    ModelNotFoundError,
    ModelRegistry,
)
from harness_prediction.store import ForecastStore
from harness_prediction.types import (
    DataKind,
    Forecast,
    ModelCard,
    ModelStatus,
    RankingPolicy,
    Record,
)

MAX_HISTORY: Final = 250
SAMPLE_WARNING: Final = (
    "SAMPLE DATA: made from invented prices. It says nothing about real stocks. Do not trade on it."
)
EXPERIMENTAL_WARNING: Final = (
    "EXPERIMENTAL MODEL: this model has not passed its release checks. "
    "Do not rely on its forecasts."
)

BACKFILL_WARNING: Final = (
    "BACKFILL: includes forecasts made after the fact. They are not live forecasts."
)
UNTESTED_BEARISH_NOTE: Final = (
    "The bearish list is not shown because this model has not passed its own test for it."
)

_logger = logging.getLogger(__name__)


class ErrorCode(StrEnum):
    """Why a call failed."""

    UNKNOWN_TOOL = "unknown_tool"
    INVALID_ARGUMENTS = "invalid_arguments"
    NOT_FOUND = "not_found"
    MODEL_DAMAGED = "model_damaged"
    INTERNAL = "internal"


class ToolError(Record):
    code: ErrorCode
    message: str = Field(description="Safe to show to a user")


class ToolSpec(Record):
    """What a caller needs to know to use a tool."""

    name: str
    description: str
    input_schema: dict[str, Any]


class ToolResult(Record):
    """Outcome of a call. Always show ``warning`` to the user together with ``data``."""

    ok: bool
    data: dict[str, Any] | None = None
    warning: str | None = None
    error: ToolError | None = None


def _upper(value: object) -> object:
    return value.strip().upper() if isinstance(value, str) else value


InstrumentId = Annotated[
    str,
    BeforeValidator(_upper),
    Field(
        pattern=r"^[A-Z][A-Z0-9_]{0,15}:[A-Z0-9][A-Z0-9&._-]{0,31}$",
        description="EXCHANGE:SYMBOL, for example NSE:RELIANCE",
    ),
]
Horizon = Annotated[
    int, Field(ge=1, le=250, description="Forecast length in trading sessions, for example 5 or 20")
]
Kind = Annotated[
    Literal["real", "sample"],
    Field(description="'sample' reads forecasts made from invented prices, for testing only"),
]


class _Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", protected_namespaces=())


class _StockForecastArguments(_Arguments):
    instrument_id: InstrumentId
    horizon: Horizon | None = None
    data_kind: Kind = "real"


class _StockRankingsArguments(_Arguments):
    horizon: Horizon
    as_of: date | None = Field(
        default=None, description="Trading session, YYYY-MM-DD. Leave out for the newest one"
    )
    max_names: int = Field(default=10, ge=1, le=200, description="Longest allowed list")
    allow_experimental: bool = Field(
        default=False, description="Also rank stocks with a model that has not passed its checks"
    )
    data_kind: Kind = "real"


class _ForecastHistoryArguments(_Arguments):
    instrument_id: InstrumentId
    horizon: Horizon
    limit: int = Field(default=60, ge=1, le=MAX_HISTORY)
    since: date | None = Field(default=None, description="First session to include, YYYY-MM-DD")
    data_kind: Kind = "real"


class _ListModelsArguments(_Arguments):
    horizon: Horizon | None = None
    data_kind: Kind = "real"


class _ModelReportArguments(_Arguments):
    model_id: str = Field(
        pattern=MODEL_ID_PATTERN, description="An id returned by list_prediction_models"
    )


@dataclass(frozen=True)
class _Tool:
    spec: ToolSpec
    arguments: type[BaseModel]
    run: Callable[[object], ToolResult]


class _NotFoundError(Exception):
    """The arguments are fine but nothing is saved for them. The message is shown to the user."""


class PredictionTools:
    """The prediction tools behind one ``specs`` and ``call`` interface. Thread-safe."""

    def __init__(self, store: ForecastStore, registry: ModelRegistry) -> None:
        self._store = store
        self._registry = registry
        tools = (
            _tool(
                "get_stock_forecast",
                "Get the newest saved forecast for one stock: expected return, chance of a gain, "
                "chance of reaching the target and chance of hitting the loss level. "
                "Gives one forecast per horizon unless you ask for one horizon.",
                _StockForecastArguments,
                self._stock_forecast,
            ),
            _tool(
                "get_stock_rankings",
                "Get the most bullish and most bearish stocks for one horizon and one session. "
                "Either list can be empty. That is a normal answer: no stock was good enough.",
                _StockRankingsArguments,
                self._stock_rankings,
            ),
            _tool(
                "get_forecast_history",
                "Get past forecasts for one stock, newest first. A forecast with is_backfill true "
                "was made after the fact and is not a live forecast.",
                _ForecastHistoryArguments,
                self._forecast_history,
            ),
            _tool(
                "list_prediction_models",
                "List the saved prediction models, newest first, and whether each one passed its "
                "release checks.",
                _ListModelsArguments,
                self._list_models,
            ),
            _tool(
                "get_prediction_model_report",
                "Get the full card of one model: training dates, settings, test results on unseen "
                "data and every release check.",
                _ModelReportArguments,
                self._model_report,
            ),
        )
        self._tools = {tool.spec.name: tool for tool in tools}

    def specs(self) -> list[ToolSpec]:
        """Describe every tool."""
        return [tool.spec for tool in self._tools.values()]

    def input_model(self, name: str) -> type[BaseModel]:
        """The pydantic model that checks a tool's arguments."""
        return self._tools[name].arguments

    def call(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        """Run a tool. Failures come back in the result; this method does not raise."""
        try:
            tool = self._tools.get(name)
            if tool is None:
                known = ", ".join(self._tools)
                return _failure(ErrorCode.UNKNOWN_TOOL, f"Unknown tool. Use one of: {known}.")
            return tool.run(arguments)
        except _InvalidArgumentsError as error:
            return _failure(ErrorCode.INVALID_ARGUMENTS, str(error))
        except _NotFoundError as error:
            return _failure(ErrorCode.NOT_FOUND, str(error))
        except ModelNotFoundError:
            return _failure(ErrorCode.NOT_FOUND, "No model is saved under this id.")
        except ModelIntegrityError:
            _logger.exception("prediction tool %r found a damaged model", name)
            return _failure(
                ErrorCode.MODEL_DAMAGED, "The saved model files are damaged and were not used."
            )
        except Exception:
            _logger.exception("prediction tool %r failed", name)
            return _failure(ErrorCode.INTERNAL, "The tool failed. The error has been logged.")

    def _stock_forecast(self, args: _StockForecastArguments) -> ToolResult:
        saved = self._store.latest(
            args.instrument_id, args.horizon, data_kind=DataKind(args.data_kind)
        )
        if not saved:
            horizon = f" at horizon {args.horizon}" if args.horizon else ""
            raise _NotFoundError(
                f"No {args.data_kind} forecast is saved for {args.instrument_id}{horizon}."
            )
        forecasts = _one_per_spec(saved)
        return _success(
            {
                "instrument_id": args.instrument_id,
                "forecasts": [_forecast_view(forecast) for forecast in forecasts],
            },
            forecasts,
        )

    def _stock_rankings(self, args: _StockRankingsArguments) -> ToolResult:
        forecasts = self._store.session(
            args.as_of, args.horizon, data_kind=DataKind(args.data_kind)
        )
        if not forecasts:
            session = f" on {args.as_of}" if args.as_of else ""
            raise _NotFoundError(
                f"No {args.data_kind} forecasts are saved for horizon {args.horizon}{session}."
            )
        policy, bearish_tested = self._tested_limits(forecasts[0].model_id)
        shown = {"max_names": args.max_names, "allow_experimental": args.allow_experimental}
        ranking = rank(forecasts, forecasts[0].spec, policy.model_copy(update=shown))
        if ranking.bearish and not (bearish_tested or args.allow_experimental):
            note = f"{len(ranking.bullish)} bullish of {ranking.considered} stocks passed. "
            ranking = ranking.model_copy(update={"bearish": (), "note": note})
        if not (bearish_tested or args.allow_experimental):
            ranking = ranking.model_copy(update={"note": f"{ranking.note} {UNTESTED_BEARISH_NOTE}"})
        data = _to_json(ranking)
        for side, ranked in (("bullish", ranking.bullish), ("bearish", ranking.bearish)):
            data[side] = [
                {**_to_json(stock), "forecast": _forecast_view(stock.forecast)} for stock in ranked
            ]
        return _success({"model_id": forecasts[0].model_id, **data}, forecasts)

    def _tested_limits(self, model_id: str) -> tuple[RankingPolicy, bool]:
        """The limits the model was tested with, and whether its bearish list passed."""
        try:
            card = self._registry.card(model_id)
        except ModelNotFoundError:
            return RankingPolicy(), False
        low = card.report.get("portfolio", {}).get("bearish_lag_universe", {}).get("low")
        policy = RankingPolicy.model_validate(card.settings.get("policy", {}))
        return policy, low is not None and low > 0

    def _forecast_history(self, args: _ForecastHistoryArguments) -> ToolResult:
        forecasts = self._store.history(
            args.instrument_id,
            args.horizon,
            args.limit,
            args.since,
            data_kind=DataKind(args.data_kind),
        )
        return _success(
            {
                "instrument_id": args.instrument_id,
                "horizon": args.horizon,
                "count": len(forecasts),
                "live_count": sum(not forecast.is_backfill for forecast in forecasts),
                "forecasts": [_forecast_view(forecast) for forecast in forecasts],
            },
            forecasts,
        )

    def _list_models(self, args: _ListModelsArguments) -> ToolResult:
        cards = self._registry.list(horizon=args.horizon, data_kind=DataKind(args.data_kind))
        return _success(
            {"count": len(cards), "models": [_model_summary(card) for card in cards]}, cards
        )

    def _model_report(self, args: _ModelReportArguments) -> ToolResult:
        card = self._registry.card(args.model_id)
        return _success({"model": _to_json(card)}, [card])


class _InvalidArgumentsError(Exception):
    """The message lists every bad argument and is shown to the caller."""


def _tool[A: _Arguments](
    name: str, description: str, arguments: type[A], run: Callable[[A], ToolResult]
) -> _Tool:
    def parse_and_run(raw: object) -> ToolResult:
        try:
            parsed = arguments.model_validate(raw)
        except ValidationError as error:
            raise _InvalidArgumentsError(_explain(error)) from None
        return run(parsed)

    spec = ToolSpec(name=name, description=description, input_schema=arguments.model_json_schema())
    return _Tool(spec, arguments, parse_and_run)


def _explain(error: ValidationError) -> str:
    problems = error.errors(include_url=False, include_context=False, include_input=False)
    return "; ".join(
        f"{'.'.join(map(str, problem['loc'])) or 'arguments'}: {problem['msg']}"
        for problem in problems
    )


def _one_per_spec(forecasts: Iterable[Forecast]) -> list[Forecast]:
    """Pick one model per spec: newest session, then approved, then live, then created last."""
    best: dict[str, Forecast] = {}
    for forecast in sorted(
        forecasts,
        key=lambda f: (
            f.as_of_session,
            f.model_status is ModelStatus.APPROVED,
            not f.is_backfill,
            f.created_at,
        ),
    ):
        best[forecast.spec.key] = forecast
    return sorted(best.values(), key=lambda f: (f.spec.horizon, f.spec.key))


def _success(data: dict[str, Any], sources: Sequence[Forecast] | Sequence[ModelCard]) -> ToolResult:
    """Build a result whose warning depends on the records the answer came from."""
    warnings = []
    if any(source.data_kind is DataKind.SAMPLE for source in sources):
        warnings.append(SAMPLE_WARNING)
    if any(_status(source) is ModelStatus.EXPERIMENTAL for source in sources):
        warnings.append(EXPERIMENTAL_WARNING)
    if any(isinstance(source, Forecast) and source.is_backfill for source in sources):
        warnings.append(BACKFILL_WARNING)
    return ToolResult(ok=True, data=data, warning=" ".join(warnings) or None)


def _failure(code: ErrorCode, message: str) -> ToolResult:
    return ToolResult(ok=False, error=ToolError(code=code, message=message))


def _status(source: Forecast | ModelCard) -> ModelStatus:
    return source.model_status if isinstance(source, Forecast) else source.status


def _to_json(record: BaseModel) -> dict[str, Any]:
    """Dump through JSON text, which also turns NaN and infinity into null."""
    data: dict[str, Any] = json.loads(record.model_dump_json())
    return data


def _forecast_view(forecast: Forecast) -> dict[str, Any]:
    return {**_to_json(forecast), "net_expected_return": forecast.net_expected_return}


def _model_summary(card: ModelCard) -> dict[str, Any]:
    keys = {"model_id", "created_at", "spec", "status", "data_kind", "train_start", "train_end"}
    return {
        **json.loads(card.model_dump_json(include=keys)),
        "instruments": card.instruments,
        "checks_passed": sum(check.passed for check in card.checks),
        "checks_total": len(card.checks),
        "failed_checks": [check.name for check in card.checks if not check.passed],
    }
