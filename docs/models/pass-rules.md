# What passing means for a forecast model

Written on 25 December 2026, before any model was trained on real prices. It is not changed to fit a result.
If it must change, the change says why and when, and every earlier run stays in the report.

The code uses the numbers below. A test fails when this file and the code differ, so a change shows in both.

## The horizons

| Trading days | Target | Loss | Test days needed |
|---|---|---|---|
| 1 | 2% | 2% | 250 |
| 5 | 3% | 3% | 250 |
| 10 | 5% | 5% | 400 |
| 20 | 8% | 6% | 800 |

Test days are days the model had not seen when it forecast them: at least 250, and at least 40 times the horizon,
so that a range can be worked out. Before them come 500 days of training. With fewer test days the answer is
**not enough history**, and that is a fail. Prices from 2022 on are too short for 20 days.

## The simple rules it must beat

| Name | The rule |
|---|---|
| `base_rate` | The historical average |
| `last_return` | Tomorrow is like today |
| `momentum_12_1` | The winners of the last 12 months, without the newest month |
| `reversal` | Last week's losers come back |
| `linear` | A small linear model on momentum and volatility |
| `equal_weight` | Hold every stock in equal parts. It forecasts nothing, so only its money is compared |

## A horizon passes only when all of this holds

1. The prices are real, they hold the stocks that left the exchange, and no feature or index member uses
   anything that was not known on that day.
2. There are enough test days.
3. Each of the four forecasts (return, chance of a gain, of the target, of the loss) has a smaller squared
   error than each of the five forecasting rules. The low end of the 90% range of the difference is above 0.
4. Each of the three chances is at most 0.05 away, on average, from how often it then happened.
5. After costs it earns more per period than each of the six rules: the low end of the 90% range of the
   difference is above 0, and it earns more in more than half of the test periods.
6. It ranks stocks (the low end of the rank correlation is above 0), its picks make money after costs, and they
   do better than the average stock.
7. A model that uses the extra Alpha158 inputs (`core+alpha158`) also earns more after costs than the same model
   without them (low end above 0). A model that does not use them has no such check.
8. It was trained and tested with exactly the settings below.
9. Renamed stocks are joined to their old prices.

The model of a run that did not pass cannot be made `active` in the app.

## An official run

- It uses all the history the source has: the LightGBM setting `years` is 15, the most it allows. The app's
  default of 5 years cannot give the 800 test days that the 20-day horizon needs, so set it before the first run.
- Every large overnight move accepted as real (the setting `real_moves`) is justified in the pull request that
  reports the run: the stock, the day and what happened.

The code does not refuse other values. The report shows `years` and how many moves were accepted, and whoever
reviews it holds the run to these two.

## Which run decides

Every run is listed by the report, the failed and the crashed ones too. For each horizon the **newest** run on
real prices that gave an answer decides: figures, or "not enough history". The report says how many of the
earlier ones passed. A run that crashed or stopped on an error gave no figures, so it decides nothing. While a
run record can't be read, no horizon reads PASS, because it may be a newer run that failed.

A newer run that fails changes nothing in the app by itself. A model that passed earlier and is not yet `active`
can still be made `active`, and an `active` one stays: the app does not block either. Stopping that is **policy,
not code**: the admin who moves models runs the report first, does not make a model `active` when its horizon
reads FAIL, and retires an `active` one.

Running again until something passes is not allowed. Another run needs a reason from outside its results, such
as more history or a fault in the data, and the pull request that reports it says which.

## Renamed stocks

They are **not joined yet**. A renamed stock looks like one company leaving and another arriving: the old symbol
counts as gone with a 50% loss, and the new one starts with no history. While this is so, **no horizon can
pass**, and every run on real prices says so.

Joining them needs the table that links symbols by ISIN. The change that joins them everywhere real data is
built (`universe.most_traded` and `as_of.market_data`) sets `renames_joined` to true here and in `rules.py`.

## The numbers the code uses

```toml
min_test_sessions = 250
min_blocks = 20          # a block is this many times shorter than the test days needed
block_horizons = 2       # days in a block, in horizons
confidence = 0.9
max_calibration_error = 0.05
renames_joined = false
baselines = ["base_rate", "last_return", "momentum_12_1", "reversal", "linear", "equal_weight"]
features = ["core", "core+alpha158"]

horizons = [
  { horizon = 1, target = 0.02, loss = 0.02 },
  { horizon = 5, target = 0.03, loss = 0.03 },
  { horizon = 10, target = 0.05, loss = 0.05 },
  { horizon = 20, target = 0.08, loss = 0.06 },
]

[settings]               # everything a run is trained and tested with, apart from the features
min_train_sessions = 500
test_sessions = 60
embargo_sessions = 0     # never less than the horizon
calibration_blocks = 3
calibration_method = "sigmoid"
bootstrap_rounds = 1000
seed = 7
most_stocks = 200

[settings.lightgbm]
trees = 200
learning_rate = 0.03
num_leaves = 15
min_data_in_leaf = 200
feature_fraction = 0.5
bagging_fraction = 0.7
lambda_l2 = 10.0

[settings.costs]         # the taxes and exchange fees are in costs.py
order_value = 100000.0
brokerage_rate = 0.0
depository_charge = 15.34
half_spread = 0.0005
impact = 0.5

[settings.policy]        # which stocks count as picks
max_names = 10
min_net_return = 0.005
bullish_min_prob = 0.55
bearish_max_prob = 0.45
bullish_max_prob_loss = 0.5
min_median_turnover = 20000000.0
allow_experimental = true
```

## The commands

`FORECAST_DIR` is `data/forecasts` unless you set it. With Docker, start each command with
`docker compose exec worker` and leave out `uv run --all-packages`.

```bash
uv run --all-packages harness-prediction report --dir data/forecasts > docs/models/forecast-report.md
uv run --all-packages harness-prediction reproduce <run id> --dir data/forecasts
```

The report holds no price. The folder with the runs does hold the prices: never commit it, and never delete a
run from it.
