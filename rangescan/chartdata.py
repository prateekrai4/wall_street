"""Chart helpers that need no Streamlit or Plotly: the volume axis ceiling, compact
numbers for labels, snapping a click to a displayed bar, and the marker read-out."""

from __future__ import annotations

import numpy as np
import pandas as pd

VOLUME_CAP_QUANTILE = 0.98   # the volume axis stops just above the typical top bars
VOLUME_CAP_FACTOR = 1.2
VOLUME_CAP_MIN_BARS = 30     # with fewer bars there is no "typical" to scale to
MAX_SPIKE_LABELS = 6
MIN_SPIKE_GAP = 0.08         # labelled spikes sit at least this share of the date range apart

MARKER_COLUMNS = ["date", "close", "volume", "rsi", "change", "days"]


def visible_bars(shown: pd.DataFrame, date_range) -> pd.DataFrame:
    """The displayed bars that overlap `date_range` (start, end), or all of them when it is None.

    A weekly, monthly or yearly bar counts when any part of its period falls in the range.
    """
    if date_range is None:
        return shown
    start, end = (pd.Timestamp(d) for d in date_range)
    return shown[(shown["end"] >= start) & (shown["start"] <= end)]


def price_axis(visible: pd.DataFrame, pad: float = 0.05) -> list[float] | None:
    """Price axis limits that fit the visible highs and lows with `pad` of the span either side."""
    if visible.empty:
        return None
    low, high = float(visible["low"].min()), float(visible["high"].max())
    gap = (high - low) * pad or max(abs(high), 1.0) * pad
    return [low - gap, high + gap]


def volume_cap(volume: pd.Series, full: bool = False) -> float | None:
    """Top of the volume axis, or None to let it autoscale.

    One huge day (an index rebalance, a takeover bid) can be 40 times the median and flatten
    every other bar. The axis stops at 1.2 times the 98th percentile of the displayed bars
    and the bars above it are labelled instead. None when `full` is set, when there are too
    few bars to call any typical, or when no bar reaches the cap.
    """
    values = pd.Series(volume).dropna()
    if full or len(values) < VOLUME_CAP_MIN_BARS:
        return None
    cap = float(values.quantile(VOLUME_CAP_QUANTILE)) * VOLUME_CAP_FACTOR
    return cap if cap > 0 and float(values.max()) > cap else None


def volume_spikes(shown: pd.DataFrame, cap: float) -> pd.DataFrame:
    """The bars above the cap that get a label: biggest first, at most MAX_SPIKE_LABELS of
    them, each at least MIN_SPIKE_GAP of the date range from a bigger labelled one."""
    above = shown[shown["volume"] > cap].sort_values("volume", ascending=False)
    gap = (shown["date"].iloc[-1] - shown["date"].iloc[0]) * MIN_SPIKE_GAP
    kept: list[pd.Timestamp] = []
    for date in above["date"]:
        if all(abs(date - other) > gap for other in kept):
            kept.append(date)
        if len(kept) == MAX_SPIKE_LABELS:
            break
    return above[above["date"].isin(kept)]


def compact_number(value: float) -> str:
    """1234 -> '1.2k', 367715840 -> '367.7M', 2.5e9 -> '2.5B'."""
    if not np.isfinite(value):
        return "n/a"
    for size, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "k")):
        if abs(value) >= size:
            return f"{value / size:.1f}{suffix}"
    return f"{value:.0f}"


def snap_to_bar(dates: pd.Series, when) -> pd.Timestamp:
    """The displayed bar date closest to `when`, so a click lands on a whole bar."""
    stamp = pd.Timestamp(when)
    gaps = (pd.to_datetime(dates) - stamp).abs()
    return pd.Timestamp(dates.iloc[int(np.argmin(gaps.to_numpy()))])


def marker_rows(shown: pd.DataFrame, rsi_values, markers) -> pd.DataFrame:
    """One row per marker, in date order, read from the displayed bar nearest to it.

    Columns: date, close, volume, rsi, change (close against the previous marker's close, as
    a fraction) and days (calendar days since the previous marker). The first marker has
    no change or days.
    """
    rsi_values = np.asarray(rsi_values, dtype=float)
    if not len(markers):
        return pd.DataFrame({c: pd.Series(dtype="datetime64[ns]" if c == "date" else float) for c in MARKER_COLUMNS})
    rows = []
    for stamp in sorted(pd.Timestamp(m) for m in markers):
        i = int(np.argmin((pd.to_datetime(shown["date"]) - stamp).abs().to_numpy()))
        rows.append({"date": pd.Timestamp(shown["date"].iloc[i]), "close": float(shown["close"].iloc[i]),
                     "volume": float(shown["volume"].iloc[i]), "rsi": float(rsi_values[i])})
    out = pd.DataFrame(rows, columns=MARKER_COLUMNS[:4])
    out["change"] = out["close"] / out["close"].shift(1) - 1
    out["days"] = (out["date"] - out["date"].shift(1)).dt.days
    return out[MARKER_COLUMNS]
