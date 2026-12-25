# harness-prediction

Forecasts for NSE and BSE stocks that can be checked later. It never places a trade.

For each stock and horizon (5 and 20 sessions by default) it gives four separate numbers:
expected return, chance of a gain, chance of touching a target, and chance of touching a loss
level. It then ranks stocks as bullish or bearish. **Zero stocks is a normal answer.**

## Try it

```bash
cd packages/prediction
uv sync
uv run harness-prediction demo --dir /tmp/prediction   # SAMPLE data, about one minute
uv run harness-prediction call --dir /tmp/prediction get_stock_rankings \
  '{"horizon": 5, "data_kind": "sample", "allow_experimental": true}'
uv run pytest
```

The demo prices are invented. Its results say nothing about real stocks.

## Use it

```python
from harness_prediction import (
    FileModelRegistry,
    SqliteForecastStore,
    TrainSettings,
    forecast,
    train,
)
from harness_prediction import DEFAULT_SPECS, PredictionTools

registry, store = FileModelRegistry("var/models"), SqliteForecastStore("var/forecasts.sqlite")
card = train(market_data, DEFAULT_SPECS[0], TrainSettings(), registry)  # slow, in a worker
store.save(forecast(market_data, card.model_id, registry, next_session=day))  # after each close
PredictionTools(store, registry).call("get_stock_rankings", {"horizon": 5})  # fast read
```

- `answer(...)` gives the same forecasts and, for every other member stock, the reason it has none:
  no trade that day, too little history, or an input far outside the training data. The SQLite store
  keeps only forecasts. The app's table keeps the reasons too.
- `MarketData` (`data.py`) is the only input: daily bars, the point-in-time universe, delistings.
  Real data also needs the exchange calendar. It refuses overnight moves that look like an
  unadjusted split or bonus unless you list them in `real_moves`. Smaller unadjusted corporate
  actions cannot be seen from prices, so adjust them at the source.
- `adapters.market_data_from_panel` builds it from a `packages/harness` price panel. Pass
  `point_in_time_universe=True` only with a members table that includes stocks that left.
- `connector.PredictionConnector(store, registry)` plugs into the app's `ToolRegistry`. It adds
  `get_stock_forecast`, `get_stock_rankings`, `get_forecast_history`, `list_prediction_models` and
  `get_prediction_model_report`. All are read-only and never train a model.

## Features and labels

`features.FEATURES` is the one registry. Each `FeatureSpec` has a name, a version, the number of
bars it needs and the columns it reads.

- `build_features(data)` makes the training rows. `compute(spec, data)` answers for the newest
  session. Both run the same formula, and a test compares them for a replayed day.
- With too little history the answer is `<NA>`: not available. It is never zero.
- Raise the version when a formula changes. A test compares each version with saved values.
- `alpha158.alpha158()` gives the 154 features copied in `vendor/vibe-factors` behind the same
  interface. The models don't use them yet.
- `as_of.market_data(view, "NIFTY 100", start)` makes a `MarketData` from an `AsOfView` of
  `packages/market`: prices, corporate actions and index members as known at that moment.
- `dataset.build_dataset(data)` adds the labels: the return after charges over the next 1, 5 and
  20 sessions, from the next open. Each row holds `available_at`, `feature_version` and
  `dataset_version`, and each label the time it became known.

## The forecast record

`types.Forecast` is the contract with `packages/monitoring`. All fractions: 0.05 is 5%.

| Field | Meaning |
|---|---|
| `forecast_id` | Same model, stock, session and spec always give the same id |
| `instrument_id` | `NSE:RELIANCE` style |
| `as_of_session` | Last session whose data was used. The forecast is made after its close |
| `created_at` | UTC time it was made |
| `is_backfill` | Made after the next open, or when the model or the data already had a later session. **Never score it as live** |
| `spec.horizon`, `.target`, `.loss` | Sessions, gain level, loss level (positive number) |
| `expected_return` | From entry to exit, before costs |
| `prob_positive`, `prob_target`, `prob_loss` | Three separate chances. Target and loss can both happen |
| `prob_positive_range` | How often a gain followed in the tests when the model gave about this chance. Empty when there were too few tests |
| `top_features` | Up to three features that moved `prob_positive` most, with their direction |
| `round_trip_cost` | Charges and slippage for buying and selling |
| `reference_close` | Close on `as_of_session`, on the adjusted scale of that day |
| `median_turnover`, `daily_volatility`, `regime` | What the ranking and reports group by |
| `regime` values | `up_calm`, `up_volatile`, `down_calm`, `down_volatile`, `unknown` |
| `model_id`, `model_status` | `approved` or `experimental` |
| `data_kind`, `data_fingerprint` | `real` or `sample`, and a hash of the exact input |

How to score it. Let `t` be `as_of_session`, and sessions be exchange sessions. A bar with no volume is not a
trade: ignore its prices.

- **Locked:** a bar whose high equals its low and whose close moved 1.9% or more from the last
  traded close. Up is the upper limit, down is the lower limit.
- **Entry:** open of session `t+1`. No trade that day, or a stock locked at its upper limit: no entry,
  so there is nothing to score.
- **Exit:** close of session `t+horizon`. Suspended or locked at the lower limit: the first later
  close at which it can be sold.
- **Return:** exit / entry - 1, on split-adjusted prices.
- **Target hit:** any high from `t+1` to `t+horizon` is at or above entry × (1 + target).
- **Loss hit:** any low in the same sessions is at or below entry × (1 - loss).
- **Delisted before exit:** use what holders received. If unknown, assume a 50% loss from the last
  close. The result is known one session after the later of its last trade and its delisting date;
  until then there is no result. A settlement that loses at least `loss` also counts as a loss hit.
  Never drop the stock.

`labels.build_labels` does exactly this.

## How it is kept honest

- **No lookahead:** every training run rebuilds the features from data cut at several past sessions
  and compares them. A failure names the columns that changed. Tests plant leaks and check that
  this catches them, that shuffled labels give no skill and that features a session late lose
  almost nothing (a big loss would mean they held the next session).
- **No survivorship bias:** a stock that stops trading without a delisting record is an error, and
  so is a universe member with no prices.
- **Walk-forward:** train on the past, test on the next block. Training rows whose result overlaps
  the test block are purged, plus an embargo at least as long as the horizon. A property test
  checks this over many horizons and period lengths. `report["periods"]` lists each period's
  training and test dates and results.
- **Bearish list:** tested on its own, as "these do worse than the rest". The tools show it only
  when that test passed, or when experimental models are asked for. Serving uses the same ranking
  limits and costs as the test.
- **Live before backfill:** a later backfill never replaces a live ranking, and results that
  include backfill carry a warning.
- **Six baselines:** the historical average, last return, 12-1 month momentum, short-term reversal,
  a small linear model on momentum and volatility, and holding every stock in equal parts. The
  rules may spend as much per session as the model and pay the same costs. `report["comparison"]`
  has the Brier score, log loss, daily rank correlation and return after costs of each, and
  `report["periods"][i]["compared"]` the same for every test period.
- **Calibration:** fitted on purged predictions inside the training period only. With fewer than
  1,000 rows it is always the two-parameter curve. Every report has the table of forecast against
  actual in `report["heads"][...]["reliability"]`, with a range for each group.
- **Unusual input:** a feature more than a quarter of its training width outside the training values,
  or missing where it almost never was, gives no forecast. The test leaves such stocks out of its
  lists too, and `report["unusual_inputs"]` counts them.
- **Costs:** STT, stamp duty, exchange and SEBI fees, GST, depository charge, spread and impact.
  Rates carry a start date; the BSE rate from 1 January 2027 is in.
- **Confidence ranges:** block bootstrap over sessions, because stocks on one day move together.
  Below 20 blocks (a block is twice the horizon) there is no range, and the check fails.
- **Regimes:** results are also split by up or down market and calm or volatile market.

A model is `approved` only when every check in `engine.release_checks` passes: real data, a
point-in-time universe, 250 test sessions (400 for 10 sessions, 800 for 20), better than every
baseline (in forecast error, in net return after costs, and after costs in most test periods),
calibrated, ranks stocks, and profitable after costs. Otherwise it stays `experimental`, and
rankings stay empty unless the caller asks for experimental ones. Sample data can never be approved.
On real prices a run must also use the written settings, and renamed stocks must be joined, which
they are not yet: so no real model can be approved today.

## Repeat a model

A saved model holds its data hash, date range, features, settings, seed, library versions, a hash
of this package's source, and the test report. Its id covers all of them, so changed test or cost
code gives a new model and never reuses an old approval. `reproduce(data, model_id, registry)`
trains again, saves nothing, and fails if the model or the report differs. Files are text and JSON
with hashes, never pickle. MLflow is optional: pass `tracking.MlflowTracker`.

Any edit to `features.py` changes the feature fingerprint, and `forecast` then refuses older models.
Retrain models saved before the lookahead check began to name the leaking columns.

## Every training run is written down

A training that an admin starts in the app, and `recorded_train(folder, spec, settings, load)`, first
write down what was asked, then the exact prices, then how it ended. Failed and crashed runs stay.

```bash
uv run harness-prediction report --dir /tmp/prediction              # every run, PASS or FAIL per horizon
uv run harness-prediction reproduce <run id> --dir /tmp/prediction  # train again and compare
```

The report holds no price. What passing means was written before the first run on real prices:
[docs/models/pass-rules.md](../../docs/models/pass-rules.md). The numbers are in `rules.py`.

## Make a forecast again

```bash
python -m harness_prediction.rebuild <forecast-id> --dir /tmp/prediction
```

It runs the saved model on the saved prices and fails if any number differs. For that, save the
input next to the forecasts: `InputStore("var/inputs").save(data.truncated(day))`. Each forecast
names its input in `data_fingerprint`. After an edit to `features.py` an old forecast needs the code
of its time.

In the app the worker does this every evening. Its record is the table `forecasts`, which also has
the stocks without a forecast and those that a ranking limit removed, each with the reason. The
database refuses changes, and rows whose target session has closed. The table `models` says what
each model is used for: `candidate`, `shadow`, `active` or `retired`. See
`apps/api/src/harness_api/forecasts.py`.

## Limits

- No real price data has been through it yet, so **nothing here shows that it can predict stocks**.
- Prices only: no fundamentals, news or events yet. Dividends count only if the bars include them.
- STT, stamp duty and the depository charge of past years use today's rates. The exchange fees follow
  the dated table in `packages/backtest`. BSE groups with higher fees are not modelled.
- Trying many settings and keeping the best one makes any report look too good. Keep a final
  period that nobody has looked at.
- `SqliteForecastStore` is for one machine. `PredictionTools` can't read the app's table yet.
- Forecasts are information, not investment advice.
