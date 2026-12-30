"""C-001, C-002: the 52-week snapshot, trend entries and the range linked to each alert."""

import numpy as np
import pandas as pd
import pytest

from rangescan.indicators import DOWNTREND, SIDEWAYS, UNLABELLED, UPTREND
from rangescan.watchlist import alert_ranges, snapshot, trend_entry

N = 300


def _bars(high, low, close):
    n = len(close)
    return pd.DataFrame({
        "date": pd.bdate_range("2024-01-01", periods=n),
        "open": close, "high": high, "low": low, "close": close,
        "volume": np.full(n, 1000.0), "dividends": np.zeros(n),
    })


def _flat():
    return np.full(N, 10.0), np.full(N, 8.0), np.full(N, 9.0)


def test_snapshot_values():
    high, low, close = _flat()
    high[100], low[120], close[-1] = 12.0, 6.0, 9.5
    bars = _bars(high, low, close)
    s = snapshot(bars)
    assert s["price_date"] == bars["date"].iloc[-1].strftime("%Y-%m-%d")
    assert (s["last_close"], s["high_52w"], s["low_52w"]) == (9.5, 12.0, 6.0)
    assert s["pct_from_high"] == pytest.approx(9.5 / 12.0 - 1)
    assert s["pct_from_low"] == pytest.approx(9.5 / 6.0 - 1)
    assert s["pct_from_high"] < 0 < s["pct_from_low"]


def test_bars_older_than_the_last_250_do_not_count():
    high, low, close = _flat()
    high[N - 251], low[N - 251] = 50.0, 1.0   # one bar too old
    high[N - 250], low[N - 250] = 13.0, 7.0   # oldest bar still inside
    s = snapshot(_bars(high, low, close))
    assert (s["high_52w"], s["low_52w"]) == (13.0, 7.0)


def _dates(n):
    return pd.bdate_range("2024-01-01", periods=n).to_numpy()


def _date(i, n):
    return pd.Timestamp(_dates(n)[i]).strftime("%Y-%m-%d")


def test_entry_inside_window_is_reported():
    trend = np.array([SIDEWAYS] * 10 + [UPTREND] * 3)
    assert trend_entry(trend, _dates(13), 5) == {
        "new_trend": "uptrend", "entry_date": _date(10, 13), "days_ago": 2, "previous_trend": "sideways",
    }


def test_window_edge():
    trend = np.array([SIDEWAYS] * 10 + [DOWNTREND] * 3)   # entry 2 trading days ago
    assert trend_entry(trend, _dates(13), 3)["days_ago"] == 2
    assert trend_entry(trend, _dates(13), 2) is None


def test_latest_of_two_entries_wins():
    trend = np.array([SIDEWAYS] * 5 + [DOWNTREND] * 2 + [SIDEWAYS] * 2 + [UPTREND])
    entry = trend_entry(trend, _dates(10), 10)
    assert (entry["new_trend"], entry["days_ago"], entry["previous_trend"]) == ("uptrend", 0, "sideways")


def test_moves_into_sideways_or_unlabelled_are_not_entries():
    assert trend_entry(np.array([UPTREND] * 10 + [SIDEWAYS] * 2), _dates(12), 12) is None
    assert trend_entry(np.array([SIDEWAYS] * 5 + [UNLABELLED] * 2), _dates(7), 7) is None


def test_entry_that_already_reversed_is_still_reported():
    trend = np.array([SIDEWAYS] * 5 + [UPTREND] + [SIDEWAYS] * 2)
    entry = trend_entry(trend, _dates(8), 5)
    assert (entry["new_trend"], entry["days_ago"]) == ("uptrend", 2)


def _range(status, conf_ago, end_ago=None, horizon="short", support=10.0):
    direction = {"broken_up": "up", "broken_down": "down"}.get(status, np.nan)
    return {"asx_code": "AAA", "horizon": horizon, "status": status, "support": support, "resistance": support + 2,
            "confirmation_date": f"conf-{conf_ago}", "end_date": np.nan if end_ago is None else f"end-{end_ago}",
            "breakout_direction": direction, "conf_days_ago": conf_ago,
            "end_days_ago": np.nan if end_ago is None else end_ago}


def _linked(ranges, days_ago=3, code="AAA"):
    alerts = pd.DataFrame({"asx_code": [code], "days_ago": [days_ago]}, index=[7])
    out = alert_ranges(alerts, pd.DataFrame(ranges))
    assert list(out.index) == [7]
    return out.iloc[0]


def test_breakout_near_the_entry_wins_over_an_open_range():
    row = _linked([_range("open", 2, horizon="long"), _range("broken_down", 40, end_ago=8)])
    assert (row["range_status"], row["breakout_near_entry"], row["range_end"]) == ("broken_down", "down", "end-8")


def test_breakout_after_the_entry_also_links_and_the_closest_wins():
    row = _linked([_range("broken_up", 30, end_ago=7, support=1.0), _range("broken_down", 20, end_ago=2, support=2.0)])
    assert (row["range_support"], row["breakout_near_entry"]) == (2.0, "down")   # 1 day after vs 4 days before


def test_breakout_beyond_the_window_falls_back_to_the_latest_open_range():
    row = _linked([_range("broken_up", 40, end_ago=9), _range("open", 30, horizon="long"), _range("open", 5)])
    assert (row["range_status"], row["range_confirmed"], row["breakout_near_entry"]) == ("open", "conf-5", "")
    assert pd.isna(row["range_end"])


def test_without_an_open_range_the_latest_breakout_is_shown_unlinked():
    row = _linked([_range("broken_up", 90, end_ago=60), _range("broken_down", 50, end_ago=20)])
    assert (row["range_end"], row["breakout_near_entry"]) == ("end-20", "")


def test_stock_without_ranges_has_blank_range_columns():
    row = _linked([_range("open", 5)], code="BBB")
    assert row["range_status"] is None and row["breakout_near_entry"] == ""
