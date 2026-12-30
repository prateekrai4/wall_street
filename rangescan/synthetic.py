"""Synthetic series used by the calibration study as a guard rail.

Independent of the acceptance-test fixtures: ranges here are noisy triangle
waves rather than sine waves.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def _bars(close: np.ndarray, rng: np.random.Generator) -> pd.DataFrame:
    n = len(close)
    open_ = np.r_[close[0], close[:-1]]
    wick = np.abs(rng.normal(0, 0.005, n)) * close
    return pd.DataFrame({
        "date": pd.bdate_range("2020-01-06", periods=n),
        "open": open_,
        "high": np.maximum(open_, close) + wick,
        "low": np.minimum(open_, close) - wick,
        "close": close,
        "volume": rng.integers(10_000, 1_000_000, n).astype(float),
        "dividends": np.zeros(n),
    })


def triangle_range(seed: int, n: int = 280):
    rng = np.random.default_rng(seed)
    mid, half = rng.uniform(2, 80), rng.uniform(0.06, 0.13)
    period = rng.integers(16, 32)
    t = (np.arange(n) + rng.integers(0, period)) % period
    tri = 1 - 4 * np.abs(t / period - 0.5)  # -1..1
    close = mid * (1 + half * tri * 0.96) + rng.normal(0, 0.003 * mid, n)
    df = _bars(close, rng)
    support, resistance = mid * (1 - half), mid * (1 + half)
    df["low"] = np.maximum(df["low"], support * 0.996)
    df["high"] = np.minimum(df["high"], resistance * 1.004)
    df["low"] = np.minimum(df["low"], df[["open", "close"]].min(axis=1))
    df["high"] = np.maximum(df["high"], df[["open", "close"]].max(axis=1))
    return df, support, resistance


def drift_trend(seed: int, n: int = 280) -> pd.DataFrame:
    """Pure trend as the Spec defines it: 0.2-0.4% daily drift, 1.2% daily noise."""
    rng = np.random.default_rng(50_000 + seed)
    drift = rng.choice([-1, 1]) * rng.uniform(0.002, 0.004)
    close = rng.uniform(2, 80) * np.exp(np.cumsum(drift + rng.normal(0, 0.012, n)))
    return _bars(close, rng)
