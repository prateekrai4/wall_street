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


def sma(values: np.ndarray, window: int) -> np.ndarray:
    return pd.Series(values).rolling(window, min_periods=window).mean().to_numpy()


def atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14) -> np.ndarray:
    """Simple-average true range; uses only data up to each day."""
    prev_close = np.r_[np.nan, close[:-1]]
    tr = np.nanmax(
        np.vstack([high - low, np.abs(high - prev_close), np.abs(low - prev_close)]), axis=0
    )
    return pd.Series(tr).rolling(period, min_periods=period).mean().to_numpy()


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
