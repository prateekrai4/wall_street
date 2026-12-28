"""Watchlist: each stock's 52-week high and low and its latest trend change.

Built from the cleaned daily bars in the price cache, so it follows the prices
rather than the last range-detection run.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from . import pipeline
from .indicators import DOWNTREND, TREND_NAMES, UPTREND, trend_state

WINDOW = 250        # trading days in a 52-week high or low
ALERT_WINDOW = 20   # trend entries are kept for this many trading days

COLUMNS = [
    "asx_code", "price_date", "last_close", "high_52w", "low_52w", "pct_from_high", "pct_from_low",
    "trend", "new_trend", "entry_date", "days_ago", "previous_trend",
]


def snapshot(bars: pd.DataFrame, window: int = WINDOW) -> dict:
    """Last close and its distance from the high and low of the last `window` bars."""
    recent = bars.iloc[-window:]
    close = float(recent["close"].iloc[-1])
    high, low = float(recent["high"].max()), float(recent["low"].min())
    return {
        "price_date": pd.Timestamp(recent["date"].iloc[-1]).strftime("%Y-%m-%d"),
        "last_close": close,
        "high_52w": high,
        "low_52w": low,
        "pct_from_high": close / high - 1,
        "pct_from_low": close / low - 1,
    }


def trend_entry(trend: np.ndarray, dates, window: int) -> dict | None:
    """Latest move into an uptrend or downtrend within the last `window` bars.

    Days ago counts from the last bar (0 = the last bar). Moves into sideways or
    unlabelled are not entries.
    """
    n = len(trend)
    for i in range(n - 1, max(n - window, 1) - 1, -1):
        if trend[i] in (UPTREND, DOWNTREND) and trend[i] != trend[i - 1]:
            return {
                "new_trend": TREND_NAMES[int(trend[i])],
                "entry_date": pd.Timestamp(dates[i]).strftime("%Y-%m-%d"),
                "days_ago": n - 1 - i,
                "previous_trend": TREND_NAMES[int(trend[i - 1])],
            }
    return None


def build(codes, prices_dir: Path | str, alert_window: int = ALERT_WINDOW) -> pd.DataFrame:
    """One row per stock the pipeline can process; others are left out."""
    rows = []
    for code in codes:
        bars, _, skip = pipeline.load_clean(Path(prices_dir), code)
        if skip:
            continue
        trend = trend_state(bars["close"].to_numpy(dtype=float))
        entry = trend_entry(trend, bars["date"].to_numpy(), alert_window) or {}
        rows.append({"asx_code": code, **snapshot(bars), "trend": TREND_NAMES[int(trend[-1])], **entry})
    return pd.DataFrame(rows, columns=COLUMNS)
