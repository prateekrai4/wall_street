"""Moving averages, ATR and the daily trend state."""

from __future__ import annotations

import numpy as np
import pandas as pd

UNLABELLED, UPTREND, DOWNTREND, SIDEWAYS = 0, 1, 2, 3
TREND_NAMES = {
    UNLABELLED: "unlabelled",
    UPTREND: "uptrend",
    DOWNTREND: "downtrend",
    SIDEWAYS: "sideways",
}


# Best-fit trend windows in trading days (about 21 a month; 250 is the 52-week window)
TREND_WINDOWS = {"6 months": 126, "12 months": 250}
# A best-fit line that moves less than this share of the window's average close is sideways
TREND_FLAT_BAND = 0.05
# Up and down trends are graded slight, moderate or high by the size of their best-fit change:
# the cut points are these percentiles of the stocks trending the same way
TREND_TIERS = ("slight", "moderate", "high")
TREND_TIER_QUANTILES = (1 / 3, 2 / 3)
TREND_TIER_TOLERANCE = 1e-9   # a change this close to a cut counts as on it, so rounding noise cannot split a tie


def sma(values: np.ndarray, window: int) -> np.ndarray:
    return pd.Series(values).rolling(window, min_periods=window).mean().to_numpy()


def atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14) -> np.ndarray:
    """Simple-average true range; uses only data up to each day."""
    prev_close = np.r_[np.nan, close[:-1]]
    tr = np.nanmax(
        np.vstack([high - low, np.abs(high - prev_close), np.abs(low - prev_close)]), axis=0
    )
    return pd.Series(tr).rolling(period, min_periods=period).mean().to_numpy()


def rsi(close: np.ndarray, period: int = 14) -> np.ndarray:
    """Relative Strength Index with Wilder smoothing; NaN until `period` changes exist."""
    close = np.asarray(close, dtype=float)
    out = np.full(len(close), np.nan)
    if len(close) <= period:
        return out
    change = np.diff(close)
    gain, loss = np.clip(change, 0, None), np.clip(-change, 0, None)
    avg_gain, avg_loss = gain[:period].mean(), loss[:period].mean()
    for i in range(period, len(close)):
        if i > period:
            avg_gain = (avg_gain * (period - 1) + gain[i - 1]) / period
            avg_loss = (avg_loss * (period - 1) + loss[i - 1]) / period
        out[i] = 100.0 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss)
    return out


def best_fit(close: np.ndarray, window: int) -> tuple[float, float, float] | None:
    """Least-squares straight line through the last `window` closes.

    Returns (line value at the window's first bar, slope per bar, change along the
    line as a share of the window's average close), or None when there are fewer
    than `window` closes.
    """
    close = np.asarray(close, dtype=float)
    if len(close) < window:
        return None
    y = close[-window:]
    slope, start = np.polyfit(np.arange(window), y, 1)
    return float(start), float(slope), float(slope * (window - 1) / y.mean())


def fit_change(close: np.ndarray, window: int) -> float:
    """The best-fit line's change over the window as a share of the average close (NaN without a full window)."""
    fit = best_fit(close, window)
    return float("nan") if fit is None else fit[2]


def magnitude_cuts(changes, flat_band: float = TREND_FLAT_BAND,
                   quantiles: tuple[float, ...] = TREND_TIER_QUANTILES) -> dict[str, tuple[float, ...]]:
    """Percentile cut points for how big up and down trends are.

    `changes` are best-fit changes (see `fit_change`) across stocks. Changes inside the
    flat band are sideways and take no part. The sizes of the up moves, and separately
    of the down moves, are each split at the given percentiles of their own group.
    """
    changes = np.asarray(changes, dtype=float)
    changes = changes[np.isfinite(changes)]
    up, down = changes[changes >= flat_band], -changes[changes <= -flat_band]
    return {
        "up": tuple(float(c) for c in np.quantile(up, quantiles)) if len(up) else (),
        "down": tuple(float(c) for c in np.quantile(down, quantiles)) if len(down) else (),
    }


def trend_label(change: float, cuts: dict[str, tuple[float, ...]], flat_band: float = TREND_FLAT_BAND) -> str:
    """Trend label from a best-fit change.

    Sideways when the change is smaller than `flat_band`. Otherwise "slight", "moderate"
    or "high" followed by "uptrend" or "downtrend", by which percentile band of its own
    direction's sizes (`cuts`) the change falls in. A change on a cut takes the higher band; the
    percentile cuts often land exactly on one stock's own change. Unlabelled when there is no change.
    """
    if not np.isfinite(change):
        return TREND_NAMES[UNLABELLED]
    if abs(change) < flat_band:
        return TREND_NAMES[SIDEWAYS]
    side = "up" if change > 0 else "down"
    tier = sum(abs(change) >= cut - TREND_TIER_TOLERANCE for cut in cuts[side])
    return f"{TREND_TIERS[tier]} {side}trend"


def trend_state(close: np.ndarray) -> np.ndarray:
    """Uptrend when SMA20 > SMA50 > SMA200, downtrend when reversed,
    sideways otherwise, unlabelled before 200 days of history."""
    s20, s50, s200 = sma(close, 20), sma(close, 50), sma(close, 200)
    state = np.full(len(close), UNLABELLED, dtype=np.int8)
    ready = ~np.isnan(s200)
    up = ready & (s20 > s50) & (s50 > s200)
    down = ready & (s20 < s50) & (s50 < s200)
    state[ready] = SIDEWAYS
    state[up] = UPTREND
    state[down] = DOWNTREND
    return state
