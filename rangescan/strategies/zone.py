"""Zone: buy near support and sell near resistance inside each confirmed range.

Each range in results/ranges.csv is traded on its own, long only, from the first
trading day after its confirmation day, with the levels known then:

- buy level = support + tolerance; sell level = resistance - tolerance
- stop = support - stop tolerance multiple x tolerance - stop ATR multiple x ATR,
  where ATR on the confirmation day = tolerance / the scanner's tolerance_atr
- a gap through a level fills at the open, otherwise the order fills at the level
- on the entry day only the stop can trigger; when a later day reaches both the
  stop and the sell level, the stop is taken
- after a stop the range takes no more entries; no entry fills on a day that opens
  at or below the stop; after a sell the range can buy again from the next day
- a position open at the breakout exits at the next open; one still open at the
  end of the data is valued at the last close
- with a stop-loss or take-profit set, the higher of the stop and the stop-loss and
  the lower of the sell level and the take-profit are the levels that count, with
  the same gap and same-day rules; a stop-loss or take-profit exit leaves the range
  open for another entry from the next day, unless a stop-loss day also traded
  through the stop below support, which ends the range; each trade's stop is the
  higher of the two
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..calibrate import HOLDOUT_START
from .base import (
    GAP_STOP_LOSS, STILL_OPEN, STOP_LOSS, Filter, Inputs, Setting, Strategy, exit_levels, first_exit, holding_frame,
    trade_frame,
)

TRENDS = ("uptrend", "downtrend", "sideways", "unlabelled")
EXTRA = ["range", "horizon", "trend", "period"]
CALIBRATION, HOLDOUT = "Calibration (confirmed before 2025)", "Holdout (confirmed from 2025)"
STOP_REASONS = ("Stop", "Gap below stop")   # exits that end the range


def simulate_range(r, bars: pd.DataFrame, tolerance_atr: float, stop_tol: float = 1.0,
                   stop_atr: float = 1.0, exits: dict | None = None) -> tuple[list[dict], dict | None]:
    """Trades and the buy-and-hold holding for one range row (blank end_date while open).

    `exits` holds the optional stop_loss_pct and take_profit_pct.
    """
    dates = bars["date"].dt.strftime("%Y-%m-%d").tolist()
    if r.confirmation_date not in dates:
        return [], None
    o, h, low, c = (bars[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close"))
    n, conf = len(dates), dates.index(r.confirmation_date)
    first = conf + 1
    if first >= n:
        return [], None
    end = dates.index(r.end_date) if r.end_date else None
    last = end if end is not None else n - 1
    buy, sell = r.support + r.tolerance, r.resistance - r.tolerance
    stop = r.support - stop_tol * r.tolerance - stop_atr * r.tolerance / tolerance_atr
    # Where every position must end: the open after the breakout, or the last close
    exit_index, exit_price, final_reason = ((end + 1, o[end + 1], "Range end") if end is not None and end + 1 < n
                                            else (last, c[last], STILL_OPEN))

    trades, entry, stopped, loss, profit = [], None, False, None, None
    zone_stop, zone_sell = (stop, "Stop", "Gap below stop"), (sell, "Sell level", "Gap above sell level")

    def close(t, price, reason):
        trades.append({"entry_index": entry[0], "entry_price": entry[1], "exit_index": t,
                       "exit_price": float(price), "exit_reason": reason,
                       "stop": max(stop, loss[0]) if loss[0] is not None else stop})

    for t in range(first, last + 1):
        entry_day = entry is None
        if entry_day:
            if stopped or o[t] <= stop:
                continue
            if o[t] <= buy:
                entry = (t, float(o[t]))
            elif low[t] <= buy:
                entry = (t, float(buy))
            else:
                continue
            loss, profit = exit_levels(entry[1], exits or {})
        # Gaps first, then the stops (taken first when the day also reaches a sell); only stops on the entry day
        hit = first_exit(o[t], h[t], low[t], [zone_stop, loss], [zone_sell, profit], entry_day=entry_day)
        if hit is not None:
            close(t, *hit)
            # Trading through the stop below support ends the range, even when the higher stop-loss is credited
            through = hit[1] in (STOP_LOSS, GAP_STOP_LOSS) and low[t] <= stop
            entry, stopped = None, stopped or hit[1] in STOP_REASONS or through
    if entry is not None:
        close(exit_index, exit_price, final_reason)

    group = f"{r.asx_code} {r.horizon} {r.range_no}"
    period = CALIBRATION if r.confirmation_date < HOLDOUT_START else HOLDOUT
    rows = [{
        "trade_id": f"{group} #{i + 1}", "asx_code": r.asx_code, "group": group,
        "entry_date": dates[tr["entry_index"]], "entry_price": tr["entry_price"],
        "exit_date": dates[tr["exit_index"]], "exit_price": tr["exit_price"], "exit_reason": tr["exit_reason"],
        "days_held": tr["exit_index"] - tr["entry_index"] + 1, "stop": tr["stop"],
        "range": f"{r.horizon} {r.range_no}", "horizon": r.horizon, "trend": r.trend_at_confirmation,
        "period": period,
    } for i, tr in enumerate(trades)]
    holding = {"group": group, "asx_code": r.asx_code, "entry_date": dates[first], "entry_price": float(o[first]),
               "exit_date": dates[exit_index], "exit_price": float(exit_price),
               "available_days": exit_index - first + 1}
    return rows, holding


def simulate(inputs: Inputs, params: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    tolerance_atr = float(inputs.run_settings["tolerance_atr"])
    trades, holdings = [], []
    for r in inputs.ranges.itertuples(index=False):
        bars = inputs.bars.get(r.asx_code)
        if bars is None:
            continue
        rows, holding = simulate_range(r, bars, tolerance_atr, float(params["stop_tol"]), float(params["stop_atr"]),
                                       params)
        trades += rows
        if holding is not None:
            holdings.append(holding)
    return trade_frame(trades, EXTRA), holding_frame(holdings)


STRATEGY = Strategy(
    key="zone",
    name="Zone",
    simulate=simulate,
    description="Trades each confirmed range on its own from the day after confirmation: buys at support + "
                "tolerance, sells at resistance - tolerance, with a stop below support and an exit at the next "
                "open after the range breaks out. Buy-and-hold buys at the first open after confirmation and sells "
                "where the range's trades must end.",
    settings=(
        Setting("stop_tol", "Stop tolerance multiple", 1.0, min_value=0.0, max_value=5.0, step=0.25,
                help="Stop = support - this multiple x the range's tolerance - the ATR multiple x ATR."),
        Setting("stop_atr", "Stop ATR multiple", 1.0, min_value=0.0, max_value=5.0, step=0.25,
                help="ATR on the confirmation day, rebuilt as tolerance / the scanner's tolerance_atr."),
    ),
    filters=(Filter("trend", "Trend at confirmation", TRENDS),),
    splits=(("horizon", "Horizon"), ("trend", "Trend at confirmation"), ("period", "Period")),
    columns=(("range", "Range"), ("trend", "Trend at confirmation"), ("period", "Period")),
)
