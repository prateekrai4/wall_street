"""Stop-loss and take-profit exits (shared by every strategy) and the per-stock table, on hand-built bars."""

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from rangescan.indicators import DOWNTREND, SIDEWAYS, UNLABELLED, UPTREND
from rangescan.strategies import REGISTRY, trend
from rangescan.strategies.base import (
    EXIT_SETTINGS, GAP_STOP_LOSS, GAP_TAKE_PROFIT, STOP_LOSS, TAKE_PROFIT, TRADE_COLUMNS, exit_levels, first_exit,
    select, stock_table,
)
from rangescan.strategies.zone import simulate_range

U, UP, DN, SW = UNLABELLED, UPTREND, DOWNTREND, SIDEWAYS
LOSS, PROFIT = (95.0, STOP_LOSS, GAP_STOP_LOSS), (110.0, TAKE_PROFIT, GAP_TAKE_PROFIT)


# --- the shared rule ---------------------------------------------------------------------------------------

def test_exit_levels_are_percentages_of_the_entry_price_and_empty_means_off():
    loss, profit = exit_levels(100.0, {"stop_loss_pct": 5, "take_profit_pct": 10})
    assert loss == (pytest.approx(95.0), STOP_LOSS, GAP_STOP_LOSS)
    assert profit == (pytest.approx(110.0), TAKE_PROFIT, GAP_TAKE_PROFIT)
    for off in ({}, {"stop_loss_pct": None, "take_profit_pct": None}, {"stop_loss_pct": 0, "take_profit_pct": 0}):
        assert [level[0] for level in exit_levels(100.0, off)] == [None, None]


@pytest.mark.parametrize("bar, expected", [
    ((94.0, 96.0, 93.0), (94.0, GAP_STOP_LOSS)),         # opens below the stop-loss: fills at the open
    ((111.0, 112.0, 109.0), (111.0, GAP_TAKE_PROFIT)),   # opens above the take-profit: fills at the open
    ((100.0, 101.0, 94.0), (95.0, STOP_LOSS)),           # reaches the stop-loss during the day: fills at it
    ((100.0, 111.0, 99.0), (110.0, TAKE_PROFIT)),        # reaches the take-profit during the day
    ((100.0, 111.0, 94.0), (95.0, STOP_LOSS)),           # reaches both: the stop-loss is taken
    ((100.0, 109.0, 96.0), None),                        # reaches neither
])
def test_first_exit_order(bar, expected):
    assert first_exit(*bar, [LOSS], [PROFIT]) == expected


def test_on_the_entry_day_only_a_stop_can_trigger():
    assert first_exit(100.0, 111.0, 99.0, [LOSS], [PROFIT], entry_day=True) is None
    assert first_exit(100.0, 111.0, 94.0, [LOSS], [PROFIT], entry_day=True) == (95.0, STOP_LOSS)


def test_the_highest_stop_and_the_lowest_take_count_and_off_levels_are_skipped():
    other_stop, other_take = (97.0, "Stop", "Gap below stop"), (105.0, "Sell level", "Gap above sell level")
    assert first_exit(100.0, 101.0, 96.0, [LOSS, other_stop], [PROFIT]) == (97.0, "Stop")
    assert first_exit(100.0, 106.0, 99.0, [LOSS], [PROFIT, other_take]) == (105.0, "Sell level")
    off = (None, STOP_LOSS, GAP_STOP_LOSS)
    assert first_exit(100.0, 200.0, 1.0, [off], [(None, TAKE_PROFIT, GAP_TAKE_PROFIT)]) is None


def test_equal_stops_credit_the_first_listed():
    own_stop = (95.0, "Stop", "Gap below stop")
    assert first_exit(100.0, 101.0, 94.0, [own_stop, LOSS], [PROFIT]) == (95.0, "Stop")


def test_every_strategy_offers_the_exits_and_they_start_off():
    for strategy in REGISTRY.values():
        assert strategy.all_settings[-2:] == EXIT_SETTINGS
        assert strategy.defaults()["stop_loss_pct"] is None and strategy.defaults()["take_profit_pct"] is None


# --- Trend ---------------------------------------------------------------------------------------------------

def _trend(monkeypatch, labels, bars, exit_rule=trend.EXITS[0], **exits):
    monkeypatch.setattr(trend, "trend_state", lambda close: np.array(labels, dtype=np.int8))
    rows, _ = trend.simulate_stock("ABC", bars, exit_rule, exits)
    day = {d: i for i, d in enumerate(bars["date"].dt.strftime("%Y-%m-%d"))}
    return [(day[r["entry_date"]], day[r["exit_date"]], pytest.approx(r["exit_price"]), r["exit_reason"]) for r in rows], rows


def _flat(n, price=100.0, changes=None):
    """Flat bars at `price` (high and low 1% either side); `changes` maps a day to its (open, high, low)."""
    o = np.full(n, price)
    h, low = o * 1.01, o * 0.99
    for d, (oo, hh, ll) in (changes or {}).items():
        o[d], h[d], low[d] = oo, hh, ll
    return pd.DataFrame({"date": pd.bdate_range("2024-03-01", periods=n), "open": o, "high": h, "low": low,
                         "close": o.copy(), "volume": np.full(n, 1000.0), "dividends": np.zeros(n)})


def test_trend_take_profit_and_stop_loss_fill_during_the_day(monkeypatch):
    labels = [U, SW, UP, UP, UP, UP, UP, UP]                # signal day 2: bought at day 3's open (100)
    trades, rows = _trend(monkeypatch, labels, _flat(8, changes={5: (100.0, 111.0, 99.5)}), take_profit_pct=10)
    assert trades == [(3, 5, 110.0, TAKE_PROFIT)]              # and no new entry without a new change into uptrend
    trades, rows = _trend(monkeypatch, labels, _flat(8, changes={4: (100.0, 100.5, 94.0)}), stop_loss_pct=5)
    assert trades == [(3, 4, 95.0, STOP_LOSS)] and rows[0]["stop"] == pytest.approx(95.0)


def test_trend_gaps_fill_at_the_open_and_the_entry_day_only_stops(monkeypatch):
    labels = [U, SW, UP, UP, UP, UP, UP, UP]
    trades, _ = _trend(monkeypatch, labels, _flat(8, changes={4: (93.0, 94.0, 92.0)}), stop_loss_pct=5)
    assert trades == [(3, 4, 93.0, GAP_STOP_LOSS)]
    # The entry day reaches the take-profit (ignored) and later the stop-loss
    bars = _flat(8, changes={3: (100.0, 112.0, 99.5), 6: (100.0, 100.5, 94.0)})
    trades, _ = _trend(monkeypatch, labels, bars, stop_loss_pct=5, take_profit_pct=10)
    assert trades == [(3, 6, 95.0, STOP_LOSS)]
    trades, _ = _trend(monkeypatch, labels, _flat(8, changes={3: (100.0, 100.5, 94.0)}), stop_loss_pct=5)
    assert trades == [(3, 3, 95.0, STOP_LOSS)]


def test_trend_sell_signal_at_the_open_comes_before_the_levels(monkeypatch):
    labels = [U, SW, UP, UP, DN, DN, DN, DN]                   # sell signal on day 4: sells at day 5's open
    bars = _flat(8, changes={5: (100.0, 101.0, 90.0)})
    trades, _ = _trend(monkeypatch, labels, bars, stop_loss_pct=5)
    assert trades == [(3, 5, 100.0, "Exit signal")]


def test_trend_buys_again_only_after_a_new_change_into_uptrend(monkeypatch):
    labels = [U, SW, UP, UP, SW, UP, UP, UP, UP]               # holds through sideways by default
    bars = _flat(9, changes={4: (100.0, 100.5, 94.0)})
    trades, _ = _trend(monkeypatch, labels, bars, stop_loss_pct=5)
    assert trades == [(3, 4, 95.0, STOP_LOSS), (6, 8, 100.0, "Still open")]   # day 5 changes back into uptrend


def test_trend_gap_above_the_take_profit_fills_at_the_open(monkeypatch):
    labels = [U, SW, UP, UP, UP, UP, UP, UP]
    trades, _ = _trend(monkeypatch, labels, _flat(8, changes={5: (112.0, 113.0, 111.0)}), take_profit_pct=10)
    assert trades == [(3, 5, 112.0, GAP_TAKE_PROFIT)]


def test_trend_exit_on_a_day_that_changes_into_uptrend_buys_again_next_open(monkeypatch):
    labels = [U, SW, UP, UP, SW, UP, UP, UP]                   # day 5 changes back into uptrend
    bars = _flat(8, changes={5: (100.0, 100.5, 94.0)})         # and the stop-loss is hit that same day
    trades, _ = _trend(monkeypatch, labels, bars, stop_loss_pct=5)
    assert trades == [(3, 5, 95.0, STOP_LOSS), (6, 7, 100.0, "Still open")]


def test_trend_without_exits_is_unchanged(monkeypatch):
    labels = [U, SW, UP, UP, UP, DN, DN, DN]
    bars = _flat(8, changes={4: (100.0, 120.0, 80.0)})
    assert _trend(monkeypatch, labels, bars)[0] == [(3, 6, 100.0, "Exit signal")]
    assert _trend(monkeypatch, labels, bars, stop_loss_pct=None, take_profit_pct=None)[0] == \
        [(3, 6, 100.0, "Exit signal")]


# --- Zone ----------------------------------------------------------------------------------------------------

TOL_ATR = 0.35
BUY, SELL, STOP = 10.1, 11.9, 10 - 0.1 - 0.1 / TOL_ATR
MID = (11.0, 11.2, 10.8, 11.0)
DIP = (10.5, 10.6, 10.05, 10.3)          # fills the buy at 10.1


def _zone(days, raw=False, **exits):
    o, h, low, c = (np.array(x, dtype=float) for x in zip(*days))
    bars = pd.DataFrame({"date": pd.bdate_range("2024-03-01", periods=len(days)), "open": o, "high": h, "low": low,
                         "close": c, "volume": np.full(len(days), 1000.0), "dividends": np.zeros(len(days))})
    r = SimpleNamespace(asx_code="ABC", horizon="short", range_no=1, support=10.0, resistance=12.0, tolerance=0.1,
                        confirmation_date=bars["date"].iloc[0].strftime("%Y-%m-%d"), end_date="",
                        trend_at_confirmation="sideways")
    trades, _ = simulate_range(r, bars, TOL_ATR, exits=exits)
    if raw:
        return trades
    return [(pytest.approx(t["entry_price"]), pytest.approx(t["exit_price"]), t["exit_reason"]) for t in trades]


def test_zone_stop_loss_above_the_stop_counts_first_and_the_range_stays_open():
    # 1% stop-loss = 9.999, above the range stop (about 9.61)
    fills = _zone([MID, DIP, (10.2, 10.3, 9.95, 10.0), DIP, (11.0, 11.95, 10.9, 11.5)], stop_loss_pct=1)
    assert fills == [(BUY, BUY * 0.99, STOP_LOSS), (BUY, SELL, "Sell level")]


def test_zone_stop_below_its_own_stop_leaves_the_stop_in_charge():
    fills = _zone([MID, DIP, (10.0, 10.1, 9.5, 9.7), DIP, MID], stop_loss_pct=10)   # 9.09 is below the stop
    assert fills == [(BUY, STOP, "Stop")]                                            # and the range ends


def test_zone_take_profit_below_the_sell_level_counts_first():
    fills = _zone([MID, DIP, (10.3, 10.7, 10.2, 10.6), MID], take_profit_pct=5)      # 10.605, below 11.9
    assert fills == [(BUY, BUY * 1.05, TAKE_PROFIT)]
    fills = _zone([MID, DIP, (10.7, 10.8, 10.6, 10.7), MID], take_profit_pct=5)
    assert fills == [(BUY, 10.7, GAP_TAKE_PROFIT)]
    fills = _zone([MID, (10.5, 10.7, 10.05, 10.3), (10.4, 10.5, 10.3, 10.4)], take_profit_pct=5)
    assert fills == [(BUY, 10.4, "Still open")]                                      # entry day's 10.7 ignored


def test_zone_gap_below_the_stop_loss_fills_at_the_open_and_the_range_stays_open():
    fills = _zone([MID, DIP, (9.9, 10.0, 9.8, 9.9), DIP, (11.0, 11.95, 10.9, 11.5)], stop_loss_pct=1)
    assert fills == [(BUY, 9.9, GAP_STOP_LOSS), (BUY, SELL, "Sell level")]    # 9.9 is above the range stop


def test_zone_stop_loss_on_the_entry_day_and_before_a_sell_on_the_same_day():
    fills = _zone([MID, (10.5, 10.6, 9.95, 10.3), DIP, (11.0, 11.95, 10.9, 11.5)], stop_loss_pct=1)
    assert fills == [(BUY, BUY * 0.99, STOP_LOSS), (BUY, SELL, "Sell level")]
    fills = _zone([MID, DIP, (10.5, 11.95, 9.95, 11.0), MID], stop_loss_pct=1)   # reaches both: stop-loss
    assert fills[0] == (BUY, BUY * 0.99, STOP_LOSS)


def test_zone_a_day_through_both_stops_ends_the_range_even_when_credited_to_the_stop_loss():
    # Falls to 9.0: past the 1% stop-loss (9.999, credited because it is higher) and the range stop (about 9.61)
    fills = _zone([MID, DIP, (10.2, 10.3, 9.0, 9.2), DIP, (11.0, 11.95, 10.9, 11.5)], stop_loss_pct=1)
    assert fills == [(BUY, BUY * 0.99, STOP_LOSS)]                              # no re-entry: support broke
    fills = _zone([MID, DIP, (9.5, 9.6, 9.4, 9.5), DIP, MID], stop_loss_pct=1)   # gaps through both
    assert fills == [(BUY, 9.5, GAP_STOP_LOSS)]


def test_zone_trade_stop_is_the_stop_that_applied():
    [loose] = _zone([MID, DIP, (10.2, 10.3, 9.95, 10.0)], raw=True, stop_loss_pct=10)
    [tight] = _zone([MID, DIP, (10.2, 10.3, 9.95, 10.0)], raw=True, stop_loss_pct=1)
    assert loose["stop"] == pytest.approx(STOP) and tight["stop"] == pytest.approx(BUY * 0.99)


def test_zone_without_exits_is_unchanged():
    days = [MID, DIP, (10.3, 10.7, 10.2, 10.6), (11.0, 11.95, 10.9, 11.5)]
    assert _zone(days) == _zone(days, stop_loss_pct=None, take_profit_pct=None) == [(BUY, SELL, "Sell level")]


# --- per-stock table -----------------------------------------------------------------------------------------

def test_stock_table_ranks_stocks_by_net_profit_over_their_counted_trades():
    rows = [("A #1", "A", 10.0, 12.0), ("A #2", "A", 10.0, 9.5), ("D #1", "D", 10.0, 11.0),
            ("C #1", "C", 10.0, 8.0), ("B #1", "B", 10.0, 11.0), ("E #1", "E", 10.0, 20.0)]
    trades = pd.DataFrame([{**dict.fromkeys(TRADE_COLUMNS), "trade_id": i, "asx_code": c, "group": c,
                            "entry_price": e, "exit_price": x} for i, c, e, x in rows])
    table = stock_table(trades, select(trades, unticked={"E #1"}), 1000.0, 0.0)
    assert list(table["asx_code"]) == ["A", "B", "D", "C"]        # A +150, B and D +100 each (code order), C -200
    a = table.iloc[0]
    assert (a["trades"], a["net"], a["win_rate"], a["avg_return"]) == (2, pytest.approx(150.0), 0.5,
                                                                      pytest.approx(0.075))
    assert stock_table(trades, select(trades, off_stocks=set("ABCDE")), 1000.0, 0.0).empty
