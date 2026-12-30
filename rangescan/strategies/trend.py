"""Trend (20/50/200): hold a stock while it is in an uptrend by its moving averages.

Uses the scanner's daily trend labels (uptrend when the 20-day average is above
the 50-day, which is above the 200-day). A label is only known after the close,
so every order fills at the next open:

- buy after a day labelled uptrend whose previous day was labelled sideways or
  downtrend (a stock already in an uptrend when its labels begin waits for its
  next change)
- sell after the first day, from the entry day on, labelled downtrend, or with
  the alternative exit, labelled anything other than uptrend
- one position at a time per stock; a signal on the last day cannot fill; a
  position still open at the end of the data is valued at the last close
- with a stop-loss or take-profit set, a position also sells during the day at
  that level (at the open when the day gaps past it; the stop first when a day
  reaches both; only the stop on the entry day). A sell signal from the previous
  close fills at the open before either. After such an exit the stock waits for
  its next change into an uptrend.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..calibrate import HOLDOUT_START
from ..indicators import DOWNTREND, UNLABELLED, UPTREND, trend_state
from .base import STILL_OPEN, Inputs, Setting, Strategy, exit_levels, first_exit, holding_frame, trade_frame

EXITS = ("Turns to downtrend", "Turns sideways or down")
EXTRA = ["entry_period", "position"]
BEFORE, FROM = "Entered before 2025", "Entered from 2025"


def simulate_stock(code: str, bars: pd.DataFrame, exit_rule: str = EXITS[0],
                   exits: dict | None = None) -> tuple[list[dict], dict | None]:
    """Trades and the whole-test buy-and-hold holding for one stock's cleaned bars.

    `exits` holds the optional stop_loss_pct and take_profit_pct.
    """
    dates = bars["date"].dt.strftime("%Y-%m-%d").tolist()
    o, h, low, c = (bars[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close"))
    label = trend_state(c)
    labelled = np.flatnonzero(label != UNLABELLED)
    n = len(dates)
    if not len(labelled) or labelled[0] + 1 >= n:
        return [], None
    first = labelled[0]

    def leaves(state) -> bool:
        return state == DOWNTREND if exit_rule == EXITS[0] else state != UPTREND

    trades, entry, sell_at, loss, profit = [], None, None, None, None
    for d in range(first + 1, n):
        # During day d: an open position sells on yesterday's signal at the open, or at a stop-loss or take-profit
        if entry is not None and d >= entry:
            hit = ((float(o[d]), "Exit signal") if sell_at == d
                   else first_exit(o[d], h[d], low[d], [loss], [profit], entry_day=d == entry))
            if hit is not None:
                trades.append((entry, d, hit[0], hit[1], loss[0]))
                entry = sell_at = None
        # After day d's close: the trend label can signal a buy or a sell for the next open
        if entry is None:
            if label[d] == UPTREND and label[d - 1] not in (UPTREND, UNLABELLED) and d + 1 < n:
                entry = d + 1
                loss, profit = exit_levels(float(o[entry]), exits or {})
        elif d >= entry and sell_at is None and leaves(label[d]) and d + 1 < n:
            sell_at = d + 1
    if entry is not None:
        trades.append((entry, n - 1, c[n - 1], STILL_OPEN, loss[0]))

    rows = [{
        "trade_id": f"{code} #{i + 1}", "asx_code": code, "group": code,
        "entry_date": dates[e], "entry_price": float(o[e]), "exit_date": dates[x], "exit_price": float(price),
        "exit_reason": reason, "days_held": x - e + 1, "stop": np.nan if stop is None else float(stop),
        "entry_period": BEFORE if dates[e] < HOLDOUT_START else FROM,
        "position": STILL_OPEN if reason == STILL_OPEN else "Closed",
    } for i, (e, x, price, reason, stop) in enumerate(trades)]
    holding = {"group": code, "asx_code": code, "entry_date": dates[first + 1], "entry_price": float(o[first + 1]),
               "exit_date": dates[-1], "exit_price": float(c[-1]), "available_days": n - 1 - first}
    return rows, holding


def simulate(inputs: Inputs, params: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    trades, holdings = [], []
    for code, bars in inputs.bars.items():
        rows, holding = simulate_stock(code, bars, params["exit_rule"], params)
        trades += rows
        if holding is not None:
            holdings.append(holding)
    return trade_frame(trades, EXTRA), holding_frame(holdings)


STRATEGY = Strategy(
    key="trend",
    name="Trend (20/50/200)",
    simulate=simulate,
    description="Trades every ASX 300 stock with enough history: buys at the next open after its 20/50/200-day "
                "trend label changes into an uptrend and sells at the next open after the chosen exit. Buy-and-hold "
                "buys each stock at the open after its first labelled day and holds it to the last close.",
    settings=(
        Setting("exit_rule", "Sell when the trend", EXITS[0], options=EXITS,
                help="Turns to downtrend: hold through sideways spells. Turns sideways or down: sell as soon as "
                     "the uptrend ends."),
    ),
    splits=(("entry_period", "Entry period"), ("position", "Closed or still open")),
    columns=(("entry_period", "Entry period"), ("position", "Closed or still open")),
)
