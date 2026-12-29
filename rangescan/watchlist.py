"""Watchlist: each stock's 52-week high and low and its latest trend change.

Built from the cleaned daily bars in the price cache, so it follows the prices
rather than the last range-detection run.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from . import pipeline
from .indicators import DOWNTREND, TREND_NAMES, UNLABELLED, UPTREND, trend_state

WINDOW = 250        # trading days in a 52-week high or low
ALERT_WINDOW = 20   # trend entries are kept for this many trading days
TREND_CHANGE_MAX = 60   # Trend Alerts can compare with the trend up to this many trading days ago
NEAR_BREAKOUT = 5   # a breakout this many trading days either side of a trend entry is linked to it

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


def trend_history(codes, prices_dir: Path | str, days: int = TREND_CHANGE_MAX) -> pd.DataFrame:
    """Each stock's 20/50/200-day trend state on its last bar and on each of the `days` bars before it.

    One row per stock the pipeline can process, with columns ago_0 (the last bar) to
    ago_<days>. A state is UNLABELLED before the stock had 200 days of prices.
    """
    columns = [f"ago_{i}" for i in range(days + 1)]
    rows = []
    for code in codes:
        bars, _, skip = pipeline.load_clean(Path(prices_dir), code)
        if skip:
            continue
        recent = trend_state(bars["close"].to_numpy(dtype=float))[::-1][:days + 1]
        recent = np.r_[recent, np.full(days + 1 - len(recent), UNLABELLED)]
        rows.append({"asx_code": code, **dict(zip(columns, recent.tolist()))})
    return pd.DataFrame(rows, columns=["asx_code", *columns])


def trend_changes(history: pd.DataFrame, days: int) -> pd.DataFrame:
    """Stocks whose trend now differs from `days` trading days ago.

    Returns asx_code, trend_then (the trend `days` bars before the last bar) and
    trend_now. Moves to or from sideways count. A stock that was unlabelled then
    (under 200 days of prices) is left out: that is missing data, not a change.
    """
    last = len(history.columns) - 2   # history has ago_0 ... ago_<last> after asx_code
    if not 1 <= days <= last:
        raise ValueError(f"days must be between 1 and {last}; got {days}")
    now, then = history["ago_0"], history[f"ago_{days}"]
    changed = (now != then) & (now != UNLABELLED) & (then != UNLABELLED)
    return pd.DataFrame({
        "asx_code": history.loc[changed, "asx_code"],
        "trend_then": then[changed].map(TREND_NAMES),
        "trend_now": now[changed].map(TREND_NAMES),
    }).reset_index(drop=True)


def range_ages(ranges: pd.DataFrame, prices_dir: Path | str) -> pd.DataFrame:
    """Ranges with conf_days_ago and end_days_ago: trading days before the stock's last bar.

    end_days_ago is NaN for open ranges, and both are NaN when the stock has no
    usable prices.
    """
    out = ranges.assign(conf_days_ago=np.nan, end_days_ago=np.nan)
    for code, idx in out.groupby("asx_code").groups.items():
        bars, _, skip = pipeline.load_clean(Path(prices_dir), code)
        if skip:
            continue
        dates = bars["date"].dt.strftime("%Y-%m-%d").to_numpy()
        last = len(dates) - 1
        out.loc[idx, "conf_days_ago"] = last - np.searchsorted(dates, out.loc[idx, "confirmation_date"].to_numpy(str))
        end = out.loc[idx, "end_date"]
        ended = idx[(end.notna() & (end != "")).to_numpy()]
        out.loc[ended, "end_days_ago"] = last - np.searchsorted(dates, out.loc[ended, "end_date"].to_numpy(str))
    return out


def _alert_range(days_ago: float, stock_ranges: pd.DataFrame, near: int) -> tuple[pd.Series | None, bool]:
    gap = (stock_ranges["end_days_ago"] - days_ago).abs()
    linked = stock_ranges[gap <= near]
    if len(linked):
        return linked.loc[gap[linked.index].sort_values(kind="stable").index[0]], True
    open_ = stock_ranges[stock_ranges["status"] == "open"]
    if len(open_):
        return open_.sort_values("conf_days_ago", kind="stable").iloc[0], False
    broken = stock_ranges.dropna(subset=["end_days_ago"])
    if len(broken):
        return broken.sort_values("end_days_ago", kind="stable").iloc[0], False
    return None, False


def alert_ranges(alerts: pd.DataFrame, ranges: pd.DataFrame, near: int = NEAR_BREAKOUT) -> pd.DataFrame:
    """Each trend alert with the stock's range most relevant to it.

    In order: the breakout closest to the trend entry within `near` trading days
    either side, else the latest confirmed open range, else the latest breakout.
    `ranges` must carry the range_ages columns. breakout_near_entry is "up" or
    "down" for a linked breakout and "" otherwise.
    """
    columns = ["range_horizon", "range_status", "range_support", "range_resistance",
               "range_confirmed", "range_end", "breakout_near_entry"]
    rows = []
    by_code = dict(tuple(ranges.groupby("asx_code")))
    for code, days_ago in zip(alerts["asx_code"], alerts["days_ago"]):
        r, linked = _alert_range(days_ago, by_code[code], near) if code in by_code else (None, False)
        if r is None:
            rows.append(dict.fromkeys(columns, None) | {"breakout_near_entry": ""})
            continue
        rows.append({
            "range_horizon": r["horizon"], "range_status": r["status"], "range_support": r["support"],
            "range_resistance": r["resistance"], "range_confirmed": r["confirmation_date"],
            "range_end": r["end_date"] if r["status"] != "open" else None,
            "breakout_near_entry": r["breakout_direction"] if linked else "",
        })
    return pd.concat([alerts, pd.DataFrame(rows, columns=columns, index=alerts.index)], axis=1)
