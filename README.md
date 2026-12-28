# ASX 300 range scanner

Finds stocks in the ASX 300 that traded in repeatable flat ranges: holding above a
support level and below a resistance level while bouncing between them. It reports
those levels and judges each range walk-forward, using only what happens after the
range could first have been spotted.

This is a personal research tool. It uses Yahoo Finance prices, which are unofficial
and licensed for personal use only.

## Setup

```sh
python3.13 -m venv .venv
.venv/bin/pip install pandas numpy streamlit plotly pytest
```

Price data is already cached in `data/`. The tool reads it and never changes it.

## Run

```sh
.venv/bin/python -m rangescan calibrate          # choose default settings (takes a while)
.venv/bin/python -m rangescan run                # analyse the universe and write results/
.venv/bin/streamlit run app/streamlit_app.py     # open the app
```

The app has three tabs. **Research screener** and **Live watchlist** work in this version.
**Strategy backtest** is a placeholder for a later version.

Each stock's chart can be shown in daily, weekly, monthly or yearly periods, as candles, a
closing-price line, or both. The view only regroups the prices: ranges are always
detected on daily prices and drawn at their daily dates, and grouped candles are centred
on their period. Checkboxes add the 20-, 50- and 200-day moving averages (the same daily
averages that define the trend labels), each with a colour key that matches the legend.

Under the price chart, two panels share its time axis:

- **Volume:** each period's total, green when the period closed up and red when it
  closed down, with an optional 20-period average line.
- **RSI (14):** Wilder's method on the displayed period's closes, with lines at 70 and 30.

Both panels are display only.

## Live watchlist

The watchlist works from the cached prices and shows their date ("Prices as of ...").
Nothing is downloaded, so it is as current as the cache. Its four sections sit in
collapsible panels, all open at first. Each panel holds its own control:

- **52 wk AVG** holds two panels of its own, one above the other, each of which can be
  collapsed:
  - **Near 52-week high** and **Near 52-week low:** stocks whose last close is within the
    closeness setting of the highest high or lowest low of the last 250 trading days.
    Stocks that left the ASX 300 in the past year are included, marked in the *In index
    now* column.
- **Trend Alerts:** stocks that moved into an uptrend or a downtrend within the alert
  window, using the same 20/50/200-day trend labels as the screener. Each row shows the
  previous trend and the trend now, so a move that has already reversed is visible. A
  move back to sideways does not raise an alert.
- **Current Detected Ranges:** intact ranges, meaning confirmed ranges (short and long)
  that have not broken out, read from `results/`. Each shows where the last close sits in
  the range and the company's reliability score, hold rate, tests and number of ranges from
  all its past ranges on that horizon.

Controls and their defaults:

| Panel | Control | Default |
|---|---|---|
| 52 wk AVG | Within this % of the 52-week high or low | 2% |
| Trend Alerts | Trend alerts: entered within the last N trading days | 5 (up to 20) |
| Current Detected Ranges | Recently confirmed only | Off; when on, intact ranges confirmed within the last 60 trading days |

Click a row in any section to show that stock's chart below, with the same controls as
the screener and its range lines for both horizons. The most recent click wins.

## How ranges are found

- **Data cleaning.** Zero-volume runs (suspensions) are removed as non-trading days.
  Bars whose close sits outside their high-low range are clamped. One-day moves over
  40% that give back at least half the next day are removed. Every action is listed
  in `results/data_quality.csv`.
- **Trend.** Uptrend when the 20-day average is above the 50-day, which is above the
  200-day. Downtrend when the order is reversed. Sideways otherwise. Unlabelled before
  200 days of history.
- **Swing points.** A swing low or high of strength *k* is the extreme of the *k* bars
  either side. It only becomes known *k* bars later.
- **Confirmation (Strict rules).** On each day, using only swing points already known:
  - at least 3 swing lows within tolerance of a flat support level
  - at least 3 swing highs within tolerance of a flat resistance level
  - at least 3 alternating visits to each level, with the touches spanning at least 40
    trading days
  - closes mostly inside the band
  - a minimum width

  Tolerance, width and the "move away" distance scale with the 14-day ATR.
- **Horizons.** *Short* when the confirming touches span 40-120 trading days. *Long*
  when they span 250 or more.
- **After confirmation.** Each return to within tolerance of a level is a *test*. It
  *holds* when a later day closes clear of the touch zone by the reset distance (support +
  tolerance + reset, or resistance − tolerance − reset). A day that resolves a hold can't
  also start a new test, so price resting on or hugging a level is one test. A test
  *fails* on a breakout: 2 consecutive closes beyond the level by more than the tolerance.
  This 2-close rule is fixed rather than calibrated, because a single close outside is
  often a one-day poke. A range is never confirmed if such a breakout already happened
  after its last touch. The ex-dividend day and the next trading day are
  excused unless the drop exceeds the dividend plus the tolerance. A range ends at its
  breakout, or is marked open at the end of the data.
- **Reliability score.** The Wilson lower bound of the pooled post-confirmation hold
  rate, for each stock and horizon. It uses z = 1.645: the lower end of a two-sided 90%
  interval, which is the same as a one-sided 95% bound. Ties break on time spent in a confirmed range, then
  on the number of ranges. Fewer than 2 tests means insufficient evidence.

## Outputs (`results/`)

| File | Contents |
|---|---|
| `ranges.csv` | One row per confirmed range: levels, touch and test dates, trend label and split, tests, holds, status |
| `scores.csv` | Ranked scores per stock, horizon and trend filter |
| `data_quality.csv` | Every cleaning action by stock and date |
| `run_summary.json` | Processed and skipped stocks, range counts, data coverage, the Shape Brief return triggers, settings used |
| `calibration/` | Chosen settings, sensitivity table and holdout stability result |

## Known limitations

- **Survivorship bias.** Stocks delisted before the download have no history, so they
  are skipped.
- **Reversing spikes.** These need the next day's price to identify, so the most recent
  bar is never checked.
- **Long horizon.** With 5 years of data, most stocks have at most one or two testable
  long ranges.
- **Mid-length ranges.** Touches spanning 121-249 trading days are not searched as a
  separate horizon.
- **Formation excursions.** Before confirmation, up to the allowed share of closes (10-15%)
  may sit outside the band, so some long ranges include weeks spent outside it before they
  are confirmed.
- **Penny stocks.** When a stock only trades in tick-sized steps, a tick can be a large
  part of the tolerance.

## Tests

```sh
.venv/bin/python -B -m pytest -p no:cacheprovider -q tests/unit
.venv/bin/python -B -m pytest -p no:cacheprovider -q tests/acceptance   # needs results/ first
```
