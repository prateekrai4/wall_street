"""Trend Alerts: each stock's trend history and the stocks whose trend changed from N trading days ago."""

import numpy as np
import pandas as pd
import pytest

from rangescan.indicators import DOWNTREND, SIDEWAYS, UNLABELLED, UPTREND, trend_state
from rangescan.watchlist import TREND_CHANGE_MAX, trend_changes, trend_history

NAMES = {UPTREND: "uptrend", DOWNTREND: "downtrend", SIDEWAYS: "sideways"}


def _history(rows: dict, days: int = 3) -> pd.DataFrame:
    """Rows of (ago_0, ago_1, ...) states keyed by code."""
    return pd.DataFrame(
        [{"asx_code": code, **{f"ago_{i}": s for i, s in enumerate(states)}} for code, states in rows.items()],
        columns=["asx_code", *[f"ago_{i}" for i in range(days + 1)]],
    )


def test_changed_stocks_carry_the_old_and_new_trend():
    history = _history({
        "UP": [UPTREND, UPTREND, SIDEWAYS, SIDEWAYS],       # up now, sideways 2 days ago
        "FLIP": [DOWNTREND, DOWNTREND, DOWNTREND, UPTREND],  # reversed between 3 days ago and now
        "SAME": [UPTREND, UPTREND, UPTREND, UPTREND],
    })
    out = trend_changes(history, 2)
    assert list(out.columns) == ["asx_code", "trend_then", "trend_now"]
    assert out.to_dict("records") == [{"asx_code": "UP", "trend_then": "sideways", "trend_now": "uptrend"}]
    out = trend_changes(history, 3)
    assert out.to_dict("records") == [
        {"asx_code": "UP", "trend_then": "sideways", "trend_now": "uptrend"},
        {"asx_code": "FLIP", "trend_then": "uptrend", "trend_now": "downtrend"},
    ]


def test_moves_to_and_from_sideways_count():
    history = _history({"A": [SIDEWAYS, SIDEWAYS, UPTREND, UPTREND], "B": [UPTREND, UPTREND, SIDEWAYS, SIDEWAYS]})
    out = trend_changes(history, 2)
    assert {(r.trend_then, r.trend_now) for r in out.itertuples()} == {("uptrend", "sideways"), ("sideways", "uptrend")}


def test_only_the_trend_n_days_ago_is_compared():
    # Went sideways in between but is back where it was: no change over 3 days
    history = _history({"BACK": [UPTREND, SIDEWAYS, SIDEWAYS, UPTREND]})
    assert trend_changes(history, 3).empty
    assert len(trend_changes(history, 1)) == 1


def test_a_stock_that_was_unlabelled_then_is_not_a_change():
    history = _history({"NEW": [UPTREND, UPTREND, UNLABELLED, UNLABELLED], "OLD": [UPTREND, UPTREND, SIDEWAYS, SIDEWAYS]})
    out = trend_changes(history, 2)
    assert list(out["asx_code"]) == ["OLD"]


def test_look_back_must_be_within_the_history():
    history = _history({"A": [UPTREND, UPTREND, SIDEWAYS, SIDEWAYS]})
    for days in (0, -1, 4):
        with pytest.raises(ValueError):
            trend_changes(history, days)
    assert len(trend_changes(history, 3)) == 1   # the furthest day available


def _write_prices(prices_dir, code: str, close: np.ndarray) -> None:
    n = len(close)
    pd.DataFrame({
        "Date": pd.bdate_range("2023-01-02", periods=n), "Open": close, "High": close * 1.01, "Low": close * 0.99,
        "Close": close, "Adj Close": close, "Volume": np.full(n, 1000.0), "Dividends": np.zeros(n),
        "Stock Splits": np.zeros(n),
    }).to_csv(prices_dir / f"{code}.csv", index=False)


def test_history_is_each_stocks_trend_on_the_last_bar_and_the_bars_before(tmp_path):
    close = np.r_[np.linspace(10, 30, 200), np.linspace(30, 12, 120), np.linspace(12, 16, 60)]   # up, down, bounce
    _write_prices(tmp_path, "AAA", close)
    _write_prices(tmp_path, "BBB", close[:100])   # under 250 days: not processable, so left out
    history = trend_history(["AAA", "BBB", "MISSING"], tmp_path)
    assert list(history["asx_code"]) == ["AAA"]
    assert list(history.columns) == ["asx_code", *[f"ago_{i}" for i in range(TREND_CHANGE_MAX + 1)]]
    row = history.iloc[0]
    for days in range(TREND_CHANGE_MAX + 1):
        assert row[f"ago_{days}"] == trend_state(close[:len(close) - days])[-1], days
    assert len({row[f"ago_{d}"] for d in range(TREND_CHANGE_MAX + 1)}) > 1, "the series should change trend"


def test_history_is_unlabelled_before_a_stock_has_200_days(tmp_path):
    close = np.linspace(10, 20, 260)
    _write_prices(tmp_path, "CCC", close)
    row = trend_history(["CCC"], tmp_path, days=300).iloc[0]
    assert row["ago_0"] == UPTREND
    assert row["ago_60"] == trend_state(close[:200])[-1]
    assert row["ago_61"] == UNLABELLED     # the 199th bar: the 200-day average is not there yet
    assert row["ago_300"] == UNLABELLED    # before the first bar
