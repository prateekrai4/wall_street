"""Data hygiene: suspensions, inconsistent bars and reversing spikes.

Every action is recorded so the data-quality report lists each affected
stock and date.

Note: a reversing spike can only be recognised once the next day's close is
known, so the most recent bar of a series is never flagged as a spike.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

SPIKE_MOVE = 0.40          # one-day move larger than this is a spike candidate...
SPIKE_REVERSAL_SHARE = 0.5  # ...if the next close gives back at least half of it


def _issue(code: str, date, issue: str, action: str, detail: str) -> dict:
    return {
        "asx_code": code,
        "date": pd.Timestamp(date).strftime("%Y-%m-%d"),
        "issue": issue,
        "action": action,
        "detail": detail,
    }


def _remove_zero_volume_runs(df: pd.DataFrame, code: str, issues: list) -> pd.DataFrame:
    zero = df["volume"].to_numpy() <= 0
    if not zero.any():
        return df
    # Identify runs of consecutive zero-volume bars
    run_id = np.cumsum(np.r_[True, zero[1:] != zero[:-1]])
    for rid in np.unique(run_id[zero]):
        idx = np.flatnonzero((run_id == rid) & zero)
        start, end = df["date"].iloc[idx[0]], df["date"].iloc[idx[-1]]
        issues.append(_issue(
            code, start, "zero_volume_run", "removed as non-trading days",
            f"{len(idx)} bar(s) to {pd.Timestamp(end):%Y-%m-%d}",
        ))
    # Carry any dividend recorded on a removed bar to the next kept bar
    dividends = df["dividends"].to_numpy(copy=True)
    carry = 0.0
    for i in range(len(df)):
        if zero[i]:
            carry += dividends[i]
            dividends[i] = 0.0
        elif carry:
            dividends[i] += carry
            carry = 0.0
    out = df.assign(dividends=dividends)
    return out.loc[~zero].reset_index(drop=True)


def _clamp_high_low(df: pd.DataFrame, code: str, issues: list) -> pd.DataFrame:
    o, h, l, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    bad = (c > h) | (c < l) | (o > h) | (o < l)
    if not bad.any():
        return df
    for i in np.flatnonzero(bad):
        issues.append(_issue(
            code, df["date"].iloc[i], "price_outside_high_low", "clamped high/low to open and close",
            f"open {o[i]:.4f} high {h[i]:.4f} low {l[i]:.4f} close {c[i]:.4f}",
        ))
    out = df.copy()
    out["high"] = np.maximum.reduce([h, o, c])
    out["low"] = np.minimum.reduce([l, o, c])
    return out


def _remove_reversing_spikes(df: pd.DataFrame, code: str, issues: list) -> pd.DataFrame:
    c = df["close"].to_numpy()
    if len(c) < 3:
        return df
    drop = np.zeros(len(c), dtype=bool)
    for t in range(1, len(c) - 1):
        move = c[t] - c[t - 1]
        if c[t - 1] <= 0 or abs(move) / c[t - 1] <= SPIKE_MOVE:
            continue
        if abs(c[t + 1] - c[t - 1]) < SPIKE_REVERSAL_SHARE * abs(move):
            drop[t] = True
            issues.append(_issue(
                code, df["date"].iloc[t], "reversing_spike", "removed bad bar",
                f"close {c[t - 1]:.4f} -> {c[t]:.4f} -> {c[t + 1]:.4f}",
            ))
    if not drop.any():
        return df
    return df.loc[~drop].reset_index(drop=True)


def clean(df: pd.DataFrame, code: str) -> tuple[pd.DataFrame, list[dict]]:
    """Return cleaned bars and the list of hygiene actions taken."""
    issues: list[dict] = []
    out = _remove_zero_volume_runs(df, code, issues)
    out = _clamp_high_low(out, code, issues)
    out = _remove_reversing_spikes(out, code, issues)
    return out.reset_index(drop=True), issues
