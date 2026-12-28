"""Range Reliability Score and screener ranking."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

Z_90 = 1.6448536269514722  # lower end of a two-sided 90% interval (a one-sided 95% bound)
MIN_TESTS = 2
TREND_FILTERS = ("all", "uptrend", "downtrend", "sideways", "unlabelled")


def wilson_lower_bound(successes: int, n: int, z: float = Z_90) -> float:
    """Lower end of the Wilson score interval for a proportion."""
    if n <= 0:
        return float("nan")
    p = successes / n
    denom = 1 + z * z / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (centre - margin) / denom


def score_stocks(ranges: pd.DataFrame, stocks: pd.DataFrame, horizon: str, trend: str = "all") -> pd.DataFrame:
    """One row per processed stock for a horizon and trend filter, ranked.

    `stocks` has asx_code and trading_days for every processed stock, so
    stocks without ranges are listed as insufficient evidence.
    """
    sel = ranges[ranges["horizon"] == horizon]
    if trend != "all":
        sel = sel[sel["trend_at_confirmation"] == trend]
    agg = sel.groupby("asx_code").agg(
        ranges=("range_no", "size"),
        tests=("tests", "sum"),
        holds=("holds", "sum"),
        active_days=("active_days", "sum"),
        open_ranges=("status", lambda s: int((s == "open").sum())),
    )
    out = stocks[["asx_code", "trading_days"]].merge(agg, on="asx_code", how="left")
    for col in ("ranges", "tests", "holds", "active_days", "open_ranges"):
        # Selections with no ranges merge in an all-missing column; make it numeric first
        out[col] = pd.to_numeric(out[col], errors="coerce").fillna(0).astype(int)
    out["hold_rate"] = np.where(out["tests"] > 0, out["holds"] / out["tests"].where(out["tests"] > 0, 1), np.nan)
    out["time_in_range"] = out["active_days"] / out["trading_days"]
    out["insufficient_evidence"] = out["tests"] < MIN_TESTS
    out["score"] = [
        np.nan if insufficient else wilson_lower_bound(h, t)
        for h, t, insufficient in zip(out["holds"], out["tests"], out["insufficient_evidence"])
    ]
    out = out.sort_values(
        ["insufficient_evidence", "score", "time_in_range", "ranges", "asx_code"],
        ascending=[True, False, False, False, True],
        na_position="last",
    ).reset_index(drop=True)
    out.insert(0, "rank", np.arange(1, len(out) + 1))
    out.insert(1, "horizon", horizon)
    out.insert(2, "trend_filter", trend)
    return out


def score_all(ranges: pd.DataFrame, stocks: pd.DataFrame, horizons=("short", "long")) -> pd.DataFrame:
    tables = [score_stocks(ranges, stocks, h, t) for h in horizons for t in TREND_FILTERS]
    return pd.concat(tables, ignore_index=True)
