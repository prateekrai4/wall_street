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

The app has three tabs. **Research screener** works in this version. **Live watchlist**
and **Strategy backtest** are placeholders for later versions.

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
- **After confirmation.** Each return to a level is a *test*. It *holds* if price moves
  away again. It *fails* on a breakout, meaning the configured number of closes beyond
  the level by more than the tolerance. The ex-dividend day and the next trading day are
  excused unless the drop exceeds the dividend plus the tolerance. A range ends at its
  breakout, or is marked open at the end of the data.
- **Reliability score.** The 90% Wilson lower bound of the pooled post-confirmation hold
  rate, for each stock and horizon. Ties break on time spent in a confirmed range, then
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

## Tests

```sh
.venv/bin/python -B -m pytest -p no:cacheprovider -q tests/unit
.venv/bin/python -B -m pytest -p no:cacheprovider -q tests/acceptance   # needs results/ first
```
