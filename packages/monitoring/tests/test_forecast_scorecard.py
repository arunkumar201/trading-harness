from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from conftest import ist
from harness_monitoring.calendar import SessionCalendar
from harness_monitoring.clock import ManualClock
from harness_monitoring.db import Database
from harness_monitoring.forecasts.ledger import StoredForecast
from harness_monitoring.forecasts.models import Decision, Measurement, Outcome
from harness_monitoring.forecasts.scorecard import (
    Pair,
    Scorecard,
    ScorecardFilter,
    ScorecardService,
    brier_score,
    brier_skill,
    build_scorecard,
    calibration_error,
    log_loss,
    max_drawdown,
    reliability_bins,
    summarise,
    wilson_interval,
)
from test_forecast_ledger import MON, THU, TUE, WED, forecast
from test_forecast_outcomes import BASE, MOVE, Kit, bar


def pair(
    event: bool | None = True,
    *,
    net: float | None = 0.01,
    adverse: float | None = -0.01,
    hit: bool | None = None,
    late: bool = False,
    unresolved: bool = False,
    target: date = WED,
    basis: str = "base_close",
    **changes: Any,
) -> Pair:
    """``event=None`` is a forecast that still waits."""
    record = forecast(**changes)
    stored = StoredForecast(1, record, record.made_at, target, None, late, False, "h")
    common: dict[str, Any] = {
        "forecast_id": record.forecast_id,
        "revision": 1,
        "evaluated_at": ist(MON, 16),
    }
    if unresolved:
        return Pair(stored, Outcome(status="unresolved", reason="no bar", **common))
    if event is None:
        return Pair(stored, None)
    measurement = Measurement.model_validate(
        {
            "entry_price": "100",
            "exit_price": "101",
            "entry_basis": basis,
            "reference_gap": 0,
            "actual_return": 0.01,
            "net_return": net,
            "hit": event if hit is None else hit,
            "event_happened": event,
            "max_adverse": adverse,
            "max_favourable": None if adverse is None else 0.0,
            "exit_day": record.base_day,
            "missing_days": 0,
            "history_source": "t",
            "history_adjusted": True,
            "is_sample": record.is_sample,
        }
    )
    return Pair(stored, Outcome(status="scored", measurement=measurement, **common))


# --- metrics by hand


def test_wilson_interval() -> None:
    # Textbook case: 8 of 10 gives 0.490 to 0.943.
    got = wilson_interval(8, 10)
    assert got is not None
    assert got.low == pytest.approx(0.4902, abs=1e-4)
    assert got.high == pytest.approx(0.9433, abs=1e-4)
    none = wilson_interval(0, 10)
    assert none is not None
    assert none.low == 0
    assert none.high == pytest.approx(0.2775, abs=1e-4)
    assert wilson_interval(0, 0) is None


P, E = [0.9, 0.6, 0.3, 0.2], [True, False, True, False]


def test_probability_scores() -> None:
    # Brier: (0.01 + 0.36 + 0.49 + 0.04) / 4. Base rate 0.5, so the reference is 0.25.
    assert brier_score(P, E) == pytest.approx(0.225)
    assert brier_skill(P, E) == pytest.approx(0.1)
    expected = -(math.log(0.9) + math.log(0.4) + math.log(0.3) + math.log(0.8)) / 4
    assert log_loss(P, E) == pytest.approx(expected)
    assert log_loss([0.0], [True]) == pytest.approx(-math.log(1e-6))
    assert brier_skill([0.9, 0.8], [True, True]) is None


def test_calibration() -> None:
    bins = reliability_bins([0.62, 0.68, 1.0, 0.0], [True, False, True, True])
    assert [(b.lower, b.upper, b.n, b.event_rate) for b in bins] == [
        (0.0, 0.1, 1, 1.0),
        (0.6, 0.7, 2, 0.5),
        (0.9, 1.0, 1, 1.0),
    ]
    assert bins[1].mean_probability == pytest.approx(0.65)
    # (1 * 1.0 + 2 * 0.15 + 1 * 0) / 4
    assert calibration_error(bins) == pytest.approx(0.325)


def test_max_drawdown() -> None:
    # 1 -> 1.10 -> 0.88 -> 0.924: the fall from 1.10 to 0.88 is 20 percent.
    assert max_drawdown([(TUE, 1, 0.1), (THU, 1, 0.05), (WED, 1, -0.2)]) == pytest.approx(0.2)
    # A first loss counts from the starting money.
    assert max_drawdown([(TUE, 1, -0.1)]) == pytest.approx(0.1)
    # Same day: averaged. Horizon 5: a fifth of the money.
    assert max_drawdown([(TUE, 1, -0.1), (TUE, 1, 0.0)]) == pytest.approx(0.05)
    assert max_drawdown([(TUE, 5, -0.1)]) == pytest.approx(0.02)
    assert max_drawdown([(TUE, 1, 0.1)]) == 0
    assert max_drawdown([(TUE, 1, -3.0), (WED, 1, 1.0)]) == 1
    assert max_drawdown([]) is None


def test_summary_by_hand() -> None:
    got = summarise(
        [
            pair(True, net=0.02, adverse=-0.01, probability=0.9),
            pair(False, net=-0.04, adverse=-0.05, probability=0.6, basis="base_close_fallback"),
            pair(False, net=None, adverse=None, hit=True, direction="neutral", probability=0.2),
            pair(True, late=True, net=9.0),
            pair(None),
            pair(unresolved=True),
        ],
        min_sample=3,
    )
    assert (got.total, got.n, got.late, got.pending, got.unresolved) == (6, 3, 1, 1, 1)
    assert got.hit_rate == pytest.approx(2 / 3)
    assert got.base_rate == pytest.approx(1 / 3)
    assert got.mean_net_return == pytest.approx(-0.01)
    assert got.mean_max_adverse == pytest.approx(-0.03)
    assert got.worst_max_adverse == -0.05
    assert got.max_drawdown == pytest.approx(0.01)
    assert (got.n_target_days, got.overlapping, got.approximate_entries) == (1, True, 1)
    assert got.enough_data
    assert any("1 different days" in w for w in got.warnings)
    assert not summarise([pair()], min_sample=2).enough_data


def test_forecasts_without_a_result_are_said_out_loud() -> None:
    assert any("no result" in w for w in summarise([pair(), pair(unresolved=True)]).warnings)
    assert not any("no result" in w for w in summarise([pair(), pair(None)]).warnings)


def test_back_to_back_windows_do_not_overlap() -> None:
    first = pair(base_day=TUE, target=WED)
    second = pair(base_day=WED, target=THU)
    assert not summarise([first, second]).overlapping
    assert summarise([pair(base_day=TUE, target=THU), second]).overlapping


def test_empty_input_has_no_numbers() -> None:
    card = build_scorecard([], ScorecardFilter())
    numbers = card.overall.model_dump(
        include={
            "hit_rate", "hit_rate_ci95", "base_rate", "brier_score", "brier_skill", "log_loss",
            "calibration_error", "mean_net_return", "max_drawdown", "mean_max_adverse",
            "worst_max_adverse",
        }
    )  # fmt: skip
    assert len(numbers) == 11
    assert set(numbers.values()) == {None}
    assert not card.overall.enough_data
    assert Scorecard.model_validate_json(card.model_dump_json()) == card


@settings(deadline=None)  # A time limit per input fails on a busy machine.
@given(
    st.lists(
        st.tuples(st.floats(0, 1), st.booleans(), st.floats(-2, 2), st.integers(1, 20)), max_size=40
    )
)
def test_any_input_gives_sane_numbers(rows: list[tuple[float, bool, float, int]]) -> None:
    got = summarise(
        [
            pair(event, net=net, probability=p, horizon_sessions=h, target=WED + timedelta(days=i))
            for i, (p, event, net, h) in enumerate(rows)
        ]
    )
    assert sum(b.n for b in got.reliability) == got.n == len(rows)
    if rows:
        assert got.hit_rate is not None
        assert got.hit_rate_ci95 is not None
        assert got.hit_rate_ci95.low - 1e-12 <= got.hit_rate <= got.hit_rate_ci95.high + 1e-12
        assert got.max_drawdown is not None
        assert 0 <= got.max_drawdown <= 1
        assert got.calibration_error is not None
        assert 0 <= got.calibration_error <= 1
        assert all(b.lower - 1e-9 <= b.mean_probability <= b.upper + 1e-9 for b in got.reliability)


# --- filters


def test_filters_and_breakdowns() -> None:
    rejected: dict[str, Any] = {"decision": "rejected", "rejection_reasons": ["r"]}
    pairs = [
        pair(net=0.01, regime="calm"),
        pair(net=0.02, regime="wild", horizon_sessions=5),
        pair(net=-0.03, regime="calm", **rejected),
        pair(net=0.04, instrument_id="NSE:TCS", model_version="m2", base_day=WED),
        pair(net=5.0, is_sample=True),
    ]

    def card(**filters: Any) -> Scorecard:
        return build_scorecard(pairs, ScorecardFilter(**filters))

    default = card()
    assert default.overall == default.accepted
    assert default.overall.n == 3
    assert default.rejected.mean_net_return == -0.03
    assert {name: s.n for name, s in default.by_regime.items()} == {
        "calm": 1,
        "unknown": 1,
        "wild": 1,
    }
    assert card(decision=None).overall.n == 4
    assert card(decision=Decision.REJECTED).overall == default.rejected
    assert card(decision=Decision.REJECTED).accepted == default.accepted
    assert card(regime="wild").overall.mean_net_return == 0.02
    assert card(horizon_sessions=5).overall.n == 1
    assert card(instrument_id="NSE:TCS").overall.mean_net_return == 0.04
    assert card(model_version="m2").overall.n == 1
    assert card(start=WED).overall.n == 1
    assert card(end=TUE).overall.n == 2
    assert card(is_sample=True).overall.mean_net_return == 5.0
    with pytest.raises(ValueError, match="sample"):
        summarise(pairs)
    with pytest.raises(ValidationError):
        ScorecardFilter(start=WED, end=TUE)


def test_service_uses_the_newest_revision(
    db: Database, calendar: SessionCalendar, clock: ManualClock
) -> None:
    kit = Kit(db, calendar, clock)
    kit.after_close()
    kit.after_close(forecast_id="waits", horizon_sessions=4)
    kit.after_close(forecast_id="sample", is_sample=True, instrument_id="NSE:S")
    kit.after_close(forecast_id="late", made_at=ist(TUE, 15, 50), data_as_of=ist(TUE, 15))
    kit.history.put(*MOVE)
    kit.history.put(*MOVE, instrument="NSE:S", is_sample=True)
    service = ScorecardService(db, kit.ledger, min_sample=1)
    assert service.score().overall.pending == 2
    clock.set(ist(WED, 16))
    kit.evaluator.run()
    before = service.score().overall
    assert (before.total, before.n, before.pending, before.late) == (3, 1, 1, 1)
    assert before.hit_rate == 1
    assert service.score(ScorecardFilter(is_sample=True)).overall.n == 1
    assert service.score(ScorecardFilter(instrument_id="NSE:S")).overall.total == 0

    kit.history.put(BASE, bar(WED, 101, 112, 80, 90))
    kit.evaluator.re_evaluate("f1")
    after = service.score().overall
    assert (after.n, after.hit_rate) == (1, 0)
    assert after.worst_max_adverse == pytest.approx(-0.2)
