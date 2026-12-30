"""Seeded synthetic price series for acceptance tests (evaluator-owned).

The engine never imports this module.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass
class Planted:
    df: pd.DataFrame
    support: float | None = None
    resistance: float | None = None


def _frame(close: np.ndarray, rng: np.random.Generator, intraday: float = 0.006,
           volume: np.ndarray | None = None, start: str = "2021-01-04") -> pd.DataFrame:
    n = len(close)
    open_ = np.r_[close[0], close[:-1]] * (1 + rng.normal(0, intraday / 3, n))
    spread = np.abs(rng.normal(0, intraday, n)) * close
    high = np.maximum(open_, close) + spread * rng.uniform(0.2, 1.0, n)
    low = np.minimum(open_, close) - spread * rng.uniform(0.2, 1.0, n)
    if volume is None:
        volume = rng.integers(50_000, 500_000, n).astype(float)
    return pd.DataFrame({
        "date": pd.bdate_range(start, periods=n),
        "open": open_, "high": high, "low": low, "close": close,
        "volume": volume, "dividends": np.zeros(n),
    })


def ranging(seed: int, n: int = 300) -> Planted:
    """Price oscillating between planted flat support and resistance."""
    rng = np.random.default_rng(seed)
    mid = rng.uniform(5, 100)
    width = rng.uniform(0.12, 0.25)
    support, resistance = mid * (1 - width / 2), mid * (1 + width / 2)
    period = rng.uniform(18, 30)
    phase = rng.uniform(0, 2 * np.pi)
    t = np.arange(n)
    wave = np.sin(2 * np.pi * t / period + phase)
    close = mid + (resistance - mid) * wave * 0.97 + rng.normal(0, 0.004 * mid, n)
    df = _frame(close, rng)
    # Keep intraday extremes on the planted levels: wicks may only overshoot slightly
    df["low"] = np.maximum(df["low"], support * 0.995)
    df["high"] = np.minimum(df["high"], resistance * 1.005)
    df["low"] = np.minimum(df["low"], df[["open", "close"]].min(axis=1))
    df["high"] = np.maximum(df["high"], df[["open", "close"]].max(axis=1))
    return Planted(df, support, resistance)


def trending(seed: int, n: int = 300) -> Planted:
    """Pure up or down trend with noise and no planted range."""
    rng = np.random.default_rng(10_000 + seed)
    drift = rng.choice([-1, 1]) * rng.uniform(0.002, 0.004)
    returns = drift + rng.normal(0, 0.012, n)
    close = rng.uniform(5, 100) * np.exp(np.cumsum(returns))
    return Planted(_frame(close, rng))


def suspension(seed: int, n_before: int = 100, n_flat: int = 150, n_after: int = 30) -> Planted:
    """Steady trend, then a flat zero-volume suspension, then a short resumption.

    The trading segments are steady trends and the resumption is shorter than
    the 40-day minimum, so any confirmed range could only come from the flat
    suspension itself.
    """
    rng = np.random.default_rng(20_000 + seed)
    before_close = rng.uniform(5, 100) * np.exp(np.cumsum(rng.normal(0.004, 0.006, n_before)))
    level = before_close[-1]
    flat_close = np.full(n_flat, level)
    after_close = level * np.exp(np.cumsum(rng.normal(0.004, 0.006, n_after)))
    close = np.r_[before_close, flat_close, after_close]
    volume = np.r_[rng.integers(50_000, 500_000, n_before), np.zeros(n_flat), rng.integers(50_000, 500_000, n_after)]
    df = _frame(close, rng, volume=volume.astype(float))
    flat = slice(n_before, n_before + n_flat)
    for col in ("open", "high", "low", "close"):
        df.loc[df.index[flat], col] = level
    return Planted(df)
