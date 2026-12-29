"""C-003: Trend (20/50/200) entries, exits and buy-and-hold on hand-built bars.

Most tests fix the daily trend labels directly, so each rule is checked on its own;
the last ones run the real labels from closing prices.
"""

import numpy as np
import pandas as pd
import pytest

from rangescan.indicators import DOWNTREND, SIDEWAYS, UNLABELLED, UPTREND, trend_state
from rangescan.strategies import trend
from rangescan.strategies.trend import EXITS, simulate_stock

U, UP, DN, SW = UNLABELLED, UPTREND, DOWNTREND, SIDEWAYS


def _bars(n, start="2024-03-01", close=None):
    """Open = 100 + day number, close = open + 0.5, so each fill price names its day."""
    o = 100.0 + np.arange(n)
    c = o + 0.5 if close is None else np.asarray(close, dtype=float)
    return pd.DataFrame({
        "date": pd.bdate_range(start, periods=n), "open": o if close is None else c, "high": np.maximum(o, c) + 1,
        "low": np.minimum(o, c) - 1, "close": c, "volume": np.full(n, 1000.0), "dividends": np.zeros(n),
    })


@pytest.fixture()
def labelled(monkeypatch):
    """Run the strategy on given labels: returns (trades as (entry day, exit day, exit price, reason), holding)."""
    def run(labels, exit_rule=EXITS[0], start="2024-03-01"):
        labels = np.array(labels, dtype=np.int8)
        monkeypatch.setattr(trend, "trend_state", lambda close: labels)
        bars = _bars(len(labels), start)
        rows, holding = simulate_stock("ABC", bars, exit_rule)
        day = {d: i for i, d in enumerate(bars["date"].dt.strftime("%Y-%m-%d"))}
        return [(day[r["entry_date"]], day[r["exit_date"]], r["exit_price"], r["exit_reason"]) for r in rows], rows, holding
    return run


def test_buy_at_the_next_open_after_a_change_into_uptrend(labelled):
    trades, rows, _ = labelled([U, SW, SW, UP, UP, UP])
    assert trades == [(4, 5, 105.5, "Still open")]   # signal day 3, bought at day 4's open, open at the end
    assert rows[0]["entry_price"] == 104.0
    trades, _, _ = labelled([U, DN, DN, UP, UP, UP])
    assert [t[0] for t in trades] == [4]


def test_no_buy_when_the_uptrend_starts_straight_from_unlabelled(labelled):
    trades, _, _ = labelled([U, U, UP, UP, UP, UP])
    assert trades == []


def test_default_exit_holds_through_sideways_and_sells_after_the_first_downtrend_day(labelled):
    trades, _, _ = labelled([U, SW, UP, SW, SW, UP, DN, DN, SW])
    assert trades == [(3, 7, 107.0, "Exit signal")]


def test_alternative_exit_sells_after_the_first_day_out_of_uptrend(labelled):
    trades, _, _ = labelled([U, SW, UP, SW, SW, UP, DN, DN, SW], EXITS[1])
    # Out on day 3's label (sideways), then a new signal on day 5 and out again on day 6's label
    assert trades == [(3, 4, 104.0, "Exit signal"), (6, 7, 107.0, "Exit signal")]


def test_exit_signal_on_the_entry_day(labelled):
    trades, _, _ = labelled([U, SW, UP, DN, SW, SW])
    assert trades == [(3, 4, 104.0, "Exit signal")]


def test_signal_on_the_last_day_does_not_fill(labelled):
    trades, _, holding = labelled([U, SW, SW, SW, UP])
    assert trades == []
    assert holding is not None


def test_exit_signal_on_the_last_day_leaves_the_position_open(labelled):
    trades, _, _ = labelled([U, SW, UP, UP, UP, DN])
    assert trades == [(3, 5, 105.5, "Still open")]


def test_re_entry_needs_a_new_signal(labelled):
    trades, _, _ = labelled([U, SW, UP, DN, DN, SW, SW, UP, UP, UP])
    assert [t[:2] for t in trades] == [(3, 4), (8, 9)]
    assert trades[1][3] == "Still open"


def test_trade_fields_and_entry_periods(labelled):
    _, rows, _ = labelled([U, SW, UP, DN, SW, UP, UP, UP], start="2024-12-26")
    assert [r["trade_id"] for r in rows] == ["ABC #1", "ABC #2"]
    assert all(r["group"] == "ABC" and np.isnan(r["stop"]) for r in rows)
    assert rows[0]["entry_date"] == "2024-12-31" and rows[0]["entry_period"] == "Entered before 2025"
    assert rows[1]["entry_period"] == "Entered from 2025"
    assert [r["position"] for r in rows] == ["Closed", "Still open"]
    assert [r["days_held"] for r in rows] == [2, 2]


def test_buy_and_hold_from_the_open_after_the_first_labelled_day(labelled):
    _, _, holding = labelled([U, U, SW, SW, UP, DN])
    assert (holding["entry_price"], holding["exit_price"], holding["available_days"]) == (103.0, 105.5, 3)
    assert holding["group"] == "ABC"


def test_no_labelled_days_gives_nothing(labelled):
    trades, _, holding = labelled([U, U, U])
    assert trades == [] and holding is None


def _real(close):
    bars = _bars(len(close), close=close)
    rows, holding = simulate_stock("ABC", bars)
    return bars, rows, holding


def test_real_labels_steady_rise_never_changes_into_uptrend():
    _, rows, holding = _real(np.linspace(10, 30, 300))
    assert rows == [] and holding is not None


def test_real_labels_fall_then_rise_buys_after_the_first_uptrend_day():
    close = np.concatenate([np.linspace(30, 10, 230), np.linspace(10.1, 40, 170)])
    bars, rows, _ = _real(close)
    labels = trend_state(close)
    first_up = next(i for i in range(1, len(labels)) if labels[i] == UPTREND and labels[i - 1] in (SIDEWAYS, DOWNTREND))
    assert len(rows) == 1
    assert rows[0]["entry_date"] == bars["date"].iloc[first_up + 1].strftime("%Y-%m-%d")
    assert rows[0]["exit_reason"] == "Still open"
