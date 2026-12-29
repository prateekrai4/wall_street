"""C-004: the shared summariser on hand-made trades and holdings."""

import numpy as np
import pandas as pd
import pytest

from rangescan.strategies.base import (
    HOLDING_COLUMNS, TRADE_COLUMNS, max_drawdown, net_profit, select, split_table, summarise,
)

AMOUNT, COST = 1000.0, 0.01


def _trades():
    rows = [
        # trade_id, asx_code, group, entry_date, entry_price, exit_date, exit_price, reason, days_held, stop, side
        ("A #1", "A", "A1", "2024-01-02", 10.0, "2024-01-10", 11.0, "Sell level", 7, 9.0, "x"),
        ("A #2", "A", "A1", "2024-01-15", 10.0, "2024-01-20", 8.0, "Stop", 5, 9.0, "x"),
        ("B #1", "B", "B1", "2024-01-03", 20.0, "2024-01-20", 21.0, "Range end", 10, np.nan, "y"),
        ("C #1", "C", "C1", "2025-02-03", 5.0, "2025-02-20", 6.0, "Still open", 12, np.nan, "y"),
    ]
    return pd.DataFrame(rows, columns=TRADE_COLUMNS + ["side"])


def _holdings():
    rows = [
        ("A1", "A", "2024-01-02", 10.0, "2024-01-25", 9.0, 20),
        ("B1", "B", "2024-01-03", 20.0, "2024-01-22", 22.0, 15),
        ("C1", "C", "2025-02-03", 5.0, "2025-02-20", 6.0, 12),
        ("D1", "D", "2024-05-01", 1.0, "2024-06-01", 2.0, 20),   # a group with no trades never counts
    ]
    return pd.DataFrame(rows, columns=HOLDING_COLUMNS)


def _net(entry, exit_):
    return AMOUNT * (exit_ / entry * (1 - COST) - 1 - COST)


def test_net_profit_formula():
    assert net_profit([10.0], [11.0], AMOUNT, COST)[0] == pytest.approx(1000 * (1.1 * 0.99 - 1.01))
    assert net_profit([10.0], [10.0], AMOUNT, 0.0)[0] == 0.0


def test_figures_for_every_trade():
    trades, holdings = _trades(), _holdings()
    nets = [_net(10, 11), _net(10, 8), _net(20, 21), _net(5, 6)]
    f = summarise(trades, holdings, select(trades), AMOUNT, COST)
    assert f["trades"] == 4
    assert f["net"] == pytest.approx(sum(nets))
    assert f["win_rate"] == pytest.approx(3 / 4)
    assert f["avg_return"] == pytest.approx(sum(nets) / 4 / AMOUNT)
    assert f["total_return"] == pytest.approx(sum(nets) / (AMOUNT * 4))
    assert f["time_in_market"] == pytest.approx((7 + 5 + 10 + 12) / (20 + 15 + 12))
    holds = [_net(10, 9), _net(20, 22), _net(5, 6)]
    assert f["hold_net"] == pytest.approx(sum(holds))
    assert f["hold_return"] == pytest.approx(sum(holds) / (AMOUNT * 3))


def test_max_drawdown_adds_up_profits_by_exit_date():
    trades = _trades()
    nets = pd.Series([_net(10, 11), _net(10, 8), _net(20, 21), _net(5, 6)], index=trades.index)
    # By exit date: +78.0 on 01-10, then 01-20 nets the stop and the range end together (-218.0 + 29.45)
    day1, day2 = nets[0], nets[1] + nets[2]
    assert max_drawdown(trades, nets) == pytest.approx(day1 - (day1 + day2))
    assert max_drawdown(trades.iloc[[1]], nets.iloc[[1]]) == pytest.approx(-nets[1])   # a first loss counts from zero
    assert max_drawdown(trades.iloc[[0]], nets.iloc[[0]]) == 0.0


def test_excluded_trades_leave_every_figure():
    trades, holdings = _trades(), _holdings()
    counted = select(trades, off_stocks={"B"}, unticked={"A #2"})
    f = summarise(trades, holdings, counted, AMOUNT, COST)
    assert f["trades"] == 2
    assert f["net"] == pytest.approx(_net(10, 11) + _net(5, 6))
    assert f["win_rate"] == 1.0
    assert f["max_drawdown"] == 0.0
    assert f["time_in_market"] == pytest.approx((7 + 12) / (20 + 12))
    # B1's holding drops out with B's only trade; A1 stays while one of its trades counts
    assert f["hold_net"] == pytest.approx(_net(10, 9) + _net(5, 6))


def test_select_by_stock_trade_and_filter():
    trades = _trades()
    assert select(trades).all()
    assert list(select(trades, off_stocks={"A"})) == [False, False, True, True]
    assert list(select(trades, unticked={"C #1"})) == [True, True, True, False]
    assert list(select(trades, filters={"side": {"y"}})) == [False, False, True, True]
    assert not select(trades, filters={"side": set()}).any()


def test_nothing_counted():
    trades, holdings = _trades(), _holdings()
    f = summarise(trades, holdings, select(trades, off_stocks={"A", "B", "C"}), AMOUNT, COST)
    assert (f["trades"], f["net"], f["max_drawdown"], f["hold_net"]) == (0, 0.0, 0.0, 0.0)
    assert all(np.isnan(f[k]) for k in ("win_rate", "avg_return", "total_return", "time_in_market", "hold_return"))


def test_split_table_by_a_trade_column():
    trades, holdings = _trades(), _holdings()
    table = split_table(trades, holdings, select(trades, unticked={"B #1"}), AMOUNT, COST, "side")
    assert list(table["value"]) == ["x", "y"]
    x, y = table.set_index("value").loc["x"], table.set_index("value").loc["y"]
    assert (x["trades"], y["trades"]) == (2, 1)
    assert x["net"] == pytest.approx(_net(10, 11) + _net(10, 8))
    assert y["net"] == pytest.approx(_net(5, 6))
    assert y["hold_net"] == pytest.approx(_net(5, 6))   # B1 has no counted trade in this split
    assert x["time_in_market"] == pytest.approx(12 / 20)


def _days_trades():
    rows = [
        # days_held, entry, exit: net is positive when exit > entry by more than the round-trip cost
        (3, 10.0, 11.0), (8, 10.0, 9.0), (10, 10.0, 12.0), (11, 10.0, 8.0), (11, 10.0, 8.5), (25, 10.0, 15.0),
    ]
    out = pd.DataFrame(
        [("T%d" % i, "A", "G", "2024-01-02", e, "2024-02-01", x, "Exit signal", d, np.nan)
         for i, (d, e, x) in enumerate(rows)], columns=TRADE_COLUMNS)
    return out


def test_days_held_step_is_a_round_width_giving_about_25_bins():
    from rangescan.strategies.base import days_held_step
    assert days_held_step(10) == 1
    assert days_held_step(50) == 2
    assert days_held_step(120) == 5
    assert days_held_step(1061) == 50
    assert days_held_step(0) == 1


def test_days_held_table_counts_winners_and_losers_in_each_bin():
    from rangescan.strategies.base import days_held_table
    t = _days_trades()
    out = days_held_table(t, pd.Series(True, index=t.index), AMOUNT, COST, step=10)
    assert list(out["low"]) == [0, 10, 20]
    assert list(out["high"]) == [10, 20, 30]
    assert list(out["trades"]) == [3, 2, 1]            # (0,10] holds days 3, 8, 10; days 11, 11 are in (10,20]
    assert list(out["winners"]) == [2, 0, 1]
    assert list(out["losers"]) == [1, 2, 0]
    assert list(out["win_rate"]) == pytest.approx([2 / 3, 0.0, 1.0])
    first = np.mean([_net(10, 11), _net(10, 9), _net(10, 12)]) / AMOUNT
    assert out["avg_return"].iloc[0] == pytest.approx(first)


def test_days_held_table_only_uses_counted_trades_and_keeps_empty_bins():
    from rangescan.strategies.base import days_held_table
    t = _days_trades()
    counted = pd.Series([True, False, False, False, False, True], index=t.index)   # days 3 and 25
    out = days_held_table(t, counted, AMOUNT, COST, step=10)
    assert list(out["trades"]) == [1, 0, 1]
    assert np.isnan(out["win_rate"].iloc[1]) and np.isnan(out["avg_return"].iloc[1])
    assert days_held_table(t, pd.Series(False, index=t.index), AMOUNT, COST).empty


def test_a_trade_that_only_covers_its_costs_is_a_loser():
    from rangescan.strategies.base import days_held_table
    t = _days_trades().iloc[:1].assign(exit_price=10.0 * 1.0201)   # a gain, but below the ~2.02% round-trip cost
    out = days_held_table(t, pd.Series(True, index=t.index), AMOUNT, COST, step=10)
    assert (out["winners"].iloc[0], out["losers"].iloc[0]) == (0, 1)
