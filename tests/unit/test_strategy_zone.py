"""C-001, C-002: Zone fills, stops, range ends and buy-and-hold on hand-built bars."""

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from rangescan.strategies.zone import simulate_range

TOL_ATR = 0.35
# support 10, resistance 12, tolerance 0.1: buy at 10.1, sell at 11.9, stop at 10 - 0.1 - 0.1 / 0.35
BUY, SELL, STOP = 10.1, 11.9, 10 - 0.1 - 0.1 / TOL_ATR
MID = (11.0, 11.2, 10.8, 11.0)


def _bars(days):
    """Bars from (open, high, low, close); day 0 is the confirmation day."""
    o, h, l, c = (np.array(x, dtype=float) for x in zip(*days))
    return pd.DataFrame({
        "date": pd.bdate_range("2024-03-01", periods=len(days)), "open": o, "high": h, "low": l, "close": c,
        "volume": np.full(len(days), 1000.0), "dividends": np.zeros(len(days)),
    })


def _range(bars, end_day=None):
    day = lambda i: bars["date"].iloc[i].strftime("%Y-%m-%d")
    return SimpleNamespace(asx_code="ABC", horizon="short", range_no=1, support=10.0, resistance=12.0,
                           tolerance=0.1, confirmation_date=day(0), end_date=day(end_day) if end_day is not None else "",
                           trend_at_confirmation="sideways")


def _run(days, end_day=None, **stops):
    bars = _bars(days)
    trades, holding = simulate_range(_range(bars, end_day), bars, TOL_ATR, **stops)
    return bars, trades, holding


def _fills(trades):
    return [(t["entry_price"], t["exit_price"], t["exit_reason"]) for t in trades]


def _date(bars, i):
    return bars["date"].iloc[i].strftime("%Y-%m-%d")


def test_limit_buy_and_sell_at_the_levels():
    bars, trades, _ = _run([(10.5, 10.6, 10.0, 10.3), (10.5, 10.6, 10.05, 10.3), (11.0, 11.95, 10.9, 11.5), MID])
    # Day 0 touched the buy level but orders only start the day after confirmation
    assert _fills(trades) == [(BUY, SELL, "Sell level")]
    assert (trades[0]["entry_date"], trades[0]["exit_date"]) == (_date(bars, 1), _date(bars, 2))
    assert trades[0]["days_held"] == 2


def test_gaps_fill_at_the_open():
    _, trades, _ = _run([MID, (10.0, 10.2, 9.9, 10.1), (12.3, 12.5, 12.2, 12.4), MID])
    assert _fills(trades) == [(10.0, 12.3, "Gap above sell level")]


def test_one_position_at_a_time():
    _, trades, _ = _run([MID, (10.5, 10.6, 10.05, 10.3), (10.2, 10.4, 10.0, 10.2), (11.0, 11.95, 10.9, 11.5)])
    assert _fills(trades) == [(BUY, SELL, "Sell level")]


def test_second_entry_after_a_sell_starts_the_next_day():
    bars, trades, _ = _run([MID, (10.5, 10.6, 10.05, 10.3), (11.0, 11.95, 10.0, 11.5),
                            (10.5, 10.6, 10.05, 10.3), (11.0, 11.95, 10.9, 11.5)])
    # The sell day also dipped to the buy level, but re-entry waits for the next day
    assert _fills(trades) == [(BUY, SELL, "Sell level"), (BUY, SELL, "Sell level")]
    assert trades[1]["entry_date"] == _date(bars, 3)


def test_stop_fills_at_its_level_and_at_the_open_after_a_gap():
    _, trades, _ = _run([MID, (10.5, 10.6, 10.05, 10.3), (10.0, 10.1, 9.5, 9.7), MID])
    assert _fills(trades) == [(BUY, pytest.approx(STOP), "Stop")]
    _, trades, _ = _run([MID, (10.5, 10.6, 10.05, 10.3), (9.5, 9.6, 9.4, 9.5), MID])
    assert _fills(trades) == [(BUY, 9.5, "Gap below stop")]


def test_stop_is_taken_when_a_day_reaches_both_stop_and_target():
    _, trades, _ = _run([MID, (10.5, 10.6, 10.05, 10.3), (11.0, 12.5, 9.5, 11.0), MID])
    assert _fills(trades) == [(BUY, pytest.approx(STOP), "Stop")]


def test_entry_day_stop():
    _, trades, _ = _run([MID, (10.5, 10.6, 9.5, 9.7), MID])
    assert _fills(trades) == [(BUY, pytest.approx(STOP), "Stop")]
    assert trades[0]["days_held"] == 1


def test_entry_day_reaching_the_sell_level_does_not_sell():
    _, trades, _ = _run([MID, (10.5, 12.0, 10.05, 11.0), MID, MID])
    assert _fills(trades) == [(BUY, 11.0, "Still open")]


def test_no_entry_after_a_stop():
    _, trades, _ = _run([MID, (10.5, 10.6, 10.05, 10.3), (10.0, 10.1, 9.5, 9.7),
                         (10.5, 10.6, 10.05, 10.3), (11.0, 11.95, 10.9, 11.5)])
    assert len(trades) == 1 and trades[0]["exit_reason"] == "Stop"


def test_no_entry_on_a_day_opening_at_or_below_the_stop():
    _, trades, _ = _run([MID, (9.5, 10.2, 9.4, 10.1), MID])
    assert trades == []


def test_position_open_at_the_breakout_exits_at_the_next_open():
    bars, trades, holding = _run([MID, (10.5, 10.6, 10.05, 10.3), (10.4, 10.6, 10.2, 10.5),
                                  (10.4, 10.5, 10.2, 10.3), (10.6, 10.8, 10.5, 10.7), MID], end_day=3)
    assert _fills(trades) == [(BUY, 10.6, "Range end")]
    assert trades[0]["exit_date"] == _date(bars, 4)
    # Buy-and-hold: first open after confirmation to the same exit point
    assert (holding["entry_price"], holding["exit_price"]) == (10.5, 10.6)
    assert (holding["entry_date"], holding["exit_date"], holding["available_days"]) == (_date(bars, 1), _date(bars, 4), 4)


def test_position_open_at_the_end_is_valued_at_the_last_close():
    bars, trades, holding = _run([MID, (10.5, 10.6, 10.05, 10.3), (10.4, 10.6, 10.2, 10.45)])
    assert _fills(trades) == [(BUY, 10.45, "Still open")]
    assert (holding["exit_price"], holding["exit_date"], holding["available_days"]) == (10.45, _date(bars, 2), 2)


def test_breakout_on_the_last_bar_is_valued_at_the_last_close():
    _, trades, _ = _run([MID, (10.5, 10.6, 10.05, 10.3), (10.4, 10.6, 10.2, 10.45)], end_day=2)
    assert _fills(trades) == [(BUY, 10.45, "Still open")]


def test_stop_multiples_and_trade_fields():
    _, trades, _ = _run([MID, (10.5, 10.6, 10.05, 10.3), (10.0, 10.1, 9.75, 9.8), MID], stop_tol=0.5, stop_atr=0.5)
    stop = 10 - 0.5 * 0.1 - 0.5 * 0.1 / TOL_ATR   # 9.807: reached by the low of 9.75
    assert _fills(trades) == [(BUY, pytest.approx(stop), "Stop")]
    t = trades[0]
    assert (t["trade_id"], t["group"], t["range"], t["trend"]) == ("ABC short 1 #1", "ABC short 1", "short 1", "sideways")
    assert t["stop"] == pytest.approx(stop)
    assert t["period"] == "Calibration (confirmed before 2025)"


def test_confirmation_on_the_last_bar_gives_nothing():
    trades, holding = simulate_range(_range(_bars([MID])), _bars([MID]), TOL_ATR)
    assert trades == [] and holding is None
