"""The shared contract every backtest strategy follows.

A strategy turns the cached prices (and, if it needs them, the detected ranges)
into trades and buy-and-hold holdings in one shared format. The app draws each
strategy's declared settings and filters, picks the trades that count, and
totals them with summarise(), so adding a strategy needs no app code.

Each trade and each holding belongs to a group: a range for Zone, a stock for
Trend. A holding counts when at least one counted trade shares its group, so the
buy-and-hold comparison and the time in the market follow the ticked trades.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd

from .. import data, pipeline

# One row per round trip. `stop` is the stop level that applied to the trade (its own stop or a stop-loss),
# blank when there was none.
TRADE_COLUMNS = ["trade_id", "asx_code", "group", "entry_date", "entry_price", "exit_date", "exit_price",
                 "exit_reason", "days_held", "stop"]
# One buy-and-hold row per group. available_days: trading days a position could have been held.
HOLDING_COLUMNS = ["group", "asx_code", "entry_date", "entry_price", "exit_date", "exit_price", "available_days"]
STILL_OPEN = "Still open"

# Headline figures, in display order
FIGURES = {
    "trades": "Trades",
    "net": "Net profit ($)",
    "win_rate": "Win rate",
    "avg_return": "Average return per trade",
    "total_return": "Total return",
    "max_drawdown": "Max drawdown ($)",
    "time_in_market": "Time in market",
    "hold_net": "Buy-and-hold net profit ($)",
    "hold_return": "Buy-and-hold average return",
}


@dataclass(frozen=True)
class Setting:
    """One input that changes a strategy's trades. A choice when `options` is set, otherwise a number.

    A number setting whose default is None starts empty, and empty means off.
    """
    key: str
    label: str
    default: float | str | None
    options: tuple[str, ...] = ()
    min_value: float | None = None
    max_value: float | None = None
    step: float | None = None
    help: str | None = None


# Profit and loss exits every strategy gets, on top of its own exit rule. Empty means off.
EXIT_SETTINGS = (
    Setting("stop_loss_pct", "Stop-loss (%)", None, min_value=0.5, max_value=99.0, step=0.5,
            help="Sell when the price falls this far below the entry price. Empty: off."),
    Setting("take_profit_pct", "Take-profit (%)", None, min_value=0.5, max_value=1000.0, step=0.5,
            help="Sell when the price rises this far above the entry price. Empty: off."),
)
STOP_LOSS, GAP_STOP_LOSS = "Stop-loss", "Gap below stop-loss"
TAKE_PROFIT, GAP_TAKE_PROFIT = "Take-profit", "Gap above take-profit"

# An exit level for first_exit: the price, the reason when the day reaches it, the reason when the day opens past it
Level = tuple[float | None, str, str]


def exit_levels(entry_price: float, params: dict) -> tuple[Level, Level]:
    """The stop-loss and take-profit levels for a position bought at `entry_price` (None when off)."""
    loss, profit = params.get("stop_loss_pct"), params.get("take_profit_pct")
    return ((entry_price * (1 - loss / 100) if loss else None, STOP_LOSS, GAP_STOP_LOSS),
            (entry_price * (1 + profit / 100) if profit else None, TAKE_PROFIT, GAP_TAKE_PROFIT))


def first_exit(open_: float, high: float, low: float, stops: list[Level], takes: list[Level],
               entry_day: bool = False) -> tuple[float, str] | None:
    """The exit one day's bar triggers for an open long position: (fill price, reason), or None.

    Only the highest stop and the lowest take count. A day that opens at or past one fills at the open;
    otherwise a stop the day reaches fills at its level, and is taken first when the day also reaches a
    take; then a take the day reaches fills at its level. On the entry day only a stop can trigger,
    because the order of the day's moves after the entry is unknown.
    """
    stop = max((s for s in stops if s[0] is not None), key=lambda s: s[0], default=None)
    take = min((t for t in takes if t[0] is not None), key=lambda t: t[0], default=None)
    if not entry_day:
        if stop is not None and open_ <= stop[0]:
            return float(open_), stop[2]
        if take is not None and open_ >= take[0]:
            return float(open_), take[2]
    if stop is not None and low <= stop[0]:
        return float(stop[0]), stop[1]
    if not entry_day and take is not None and high >= take[0]:
        return float(take[0]), take[1]
    return None


@dataclass(frozen=True)
class Filter:
    """Tick boxes, one per value of a trade column, that choose which trades count without re-simulating."""
    column: str
    label: str
    values: tuple[str, ...]


@dataclass
class Inputs:
    bars: dict             # asx_code -> cleaned daily bars, for every stock with enough history
    ranges: pd.DataFrame   # results/ranges.csv, blanks kept as empty strings
    run_settings: dict     # the detection settings that produced the ranges


@dataclass(frozen=True)
class Strategy:
    key: str
    name: str
    simulate: Callable[[Inputs, dict], tuple[pd.DataFrame, pd.DataFrame]]
    description: str = ""
    settings: tuple[Setting, ...] = ()
    filters: tuple[Filter, ...] = ()
    splits: tuple[tuple[str, str], ...] = ()    # (trade column, heading)
    columns: tuple[tuple[str, str], ...] = ()   # extra trade columns shown with each trade: (column, heading)

    @property
    def all_settings(self) -> tuple[Setting, ...]:
        """The strategy's own settings, then the profit and loss exits every strategy shares."""
        return self.settings + EXIT_SETTINGS

    def defaults(self) -> dict:
        return {s.key: s.default for s in self.all_settings}


def load_inputs(prices_dir: Path | str, results_dir: Path | str) -> Inputs:
    bars = {}
    for code in data.load_universe()["asx_code"]:
        cleaned, _, skip = pipeline.load_clean(Path(prices_dir), code)
        if skip is None:
            bars[code] = cleaned
    base = Path(results_dir)
    # keep_default_na=False: "NAN" is a real ASX code
    ranges = pd.read_csv(base / "ranges.csv", dtype={"asx_code": str}, keep_default_na=False)
    run_settings = json.loads((base / "run_summary.json").read_text())["settings"]
    return Inputs(bars, ranges, run_settings)


def trade_frame(rows: list[dict], extra: list[str]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=TRADE_COLUMNS + extra)


def holding_frame(rows: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=HOLDING_COLUMNS)


def net_profit(entry, exit_, amount: float, cost: float):
    """Same amount in every trade, `cost` per side as a fraction: amount x (exit / entry x (1 - cost) - 1 - cost)."""
    return amount * (np.asarray(exit_, dtype=float) / np.asarray(entry, dtype=float) * (1 - cost) - 1 - cost)


def select(trades: pd.DataFrame, off_stocks=(), unticked=(), filters: dict | None = None) -> pd.Series:
    """Trades that count: stock switched on, trade ticked, and every filter column's value ticked."""
    counted = ~trades["asx_code"].isin(list(off_stocks)) & ~trades["trade_id"].isin(list(unticked))
    for column, ticked in (filters or {}).items():
        counted &= trades[column].isin(list(ticked))
    return counted


STOCK_COLUMNS = ["asx_code", "trades", "net", "win_rate", "avg_return"]


def stock_table(trades: pd.DataFrame, counted: pd.Series, amount: float, cost: float) -> pd.DataFrame:
    """Each stock with a counted trade: trades, net profit, win rate and average return, best net profit first.

    Ties keep stock code order.
    """
    t = trades[counted]
    if t.empty:
        return pd.DataFrame(columns=STOCK_COLUMNS)
    net = pd.Series(net_profit(t["entry_price"], t["exit_price"], amount, cost), index=t.index)
    grouped = net.groupby(t["asx_code"])
    table = pd.DataFrame({
        "trades": grouped.size(), "net": grouped.sum(), "win_rate": (net > 0).groupby(t["asx_code"]).mean(),
        "avg_return": grouped.mean() / amount,
    }).rename_axis("asx_code").reset_index()
    table = table.sort_values("asx_code").sort_values("net", ascending=False, kind="stable")
    return table[STOCK_COLUMNS].reset_index(drop=True)


def max_drawdown(trades: pd.DataFrame, net: pd.Series) -> float:
    """Largest fall in cumulative net profit, in dollars, with profits added up by exit date (from zero)."""
    if trades.empty:
        return 0.0
    cumulative = net.groupby(trades["exit_date"]).sum().sort_index().cumsum()
    peak = cumulative.cummax().clip(lower=0.0)
    return float(max((peak - cumulative).max(), 0.0))


def summarise(trades: pd.DataFrame, holdings: pd.DataFrame, counted: pd.Series, amount: float, cost: float) -> dict:
    """Headline figures for the counted trades and the holdings of their groups."""
    t = trades[counted]
    net = pd.Series(net_profit(t["entry_price"], t["exit_price"], amount, cost), index=t.index)
    held = holdings[holdings["group"].isin(t["group"])]
    hold_net = net_profit(held["entry_price"], held["exit_price"], amount, cost)
    n, k = len(t), len(held)
    available = held["available_days"].sum()
    return {
        "trades": n,
        "net": float(net.sum()),
        "win_rate": float((net > 0).mean()) if n else np.nan,
        "avg_return": float(net.mean() / amount) if n else np.nan,
        "total_return": float(net.sum() / (amount * n)) if n else np.nan,
        "max_drawdown": max_drawdown(t, net),
        "time_in_market": float(t["days_held"].sum() / available) if available else np.nan,
        "hold_net": float(hold_net.sum()),
        "hold_return": float(hold_net.sum() / (amount * k)) if k else np.nan,
    }


def split_table(trades: pd.DataFrame, holdings: pd.DataFrame, counted: pd.Series, amount: float, cost: float,
                column: str) -> pd.DataFrame:
    """The headline figures for each value of a trade column, in sorted order of the values."""
    rows = []
    for value in sorted(trades[column].unique()):
        figures = summarise(trades, holdings, counted & (trades[column] == value), amount, cost)
        rows.append({"value": value, **figures})
    return pd.DataFrame(rows, columns=["value", *FIGURES])


def days_held_step(max_days: float, bins: int = 25) -> int:
    """A round bin width (1, 2, 5, 10, 20, 25, 50, 100, ...) that fits `max_days` into about `bins` bins."""
    target = max(float(max_days), 1.0) / bins
    for step in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000):
        if step >= target:
            return step
    return 1000


def days_held_table(trades: pd.DataFrame, counted: pd.Series, amount: float, cost: float,
                    step: int | None = None) -> pd.DataFrame:
    """Counted trades grouped by days held: how many won and lost, the win rate and the average return per bin.

    A trade wins when its net profit is above zero. Bins are (low, high] in trading days, `step` wide, from 0.
    Returns low, high, trades, winners, losers, win_rate and avg_return (blank for an empty bin).
    """
    t = trades[counted]
    columns = ["low", "high", "trades", "winners", "losers", "win_rate", "avg_return"]
    if t.empty:
        return pd.DataFrame(columns=columns)
    step = step or days_held_step(t["days_held"].max())
    net = pd.Series(net_profit(t["entry_price"], t["exit_price"], amount, cost), index=t.index)
    top = int(np.ceil(t["days_held"].max() / step)) * step
    edges = np.arange(0, top + step, step)
    bin_of = pd.cut(t["days_held"], edges)
    rows = []
    for interval in bin_of.cat.categories:
        here = bin_of == interval
        n = int(here.sum())
        won = int((net[here] > 0).sum())
        rows.append({"low": int(interval.left), "high": int(interval.right), "trades": n, "winners": won,
                     "losers": n - won, "win_rate": won / n if n else np.nan,
                     "avg_return": float(net[here].mean() / amount) if n else np.nan})
    return pd.DataFrame(rows, columns=columns)
