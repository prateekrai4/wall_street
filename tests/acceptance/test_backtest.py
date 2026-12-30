"""C-005, C-006, C-007, C-008: the Strategy backtest tab against the price cache and results.

Expected trades and figures are recalculated here with their own code. This module
uses rangescan.strategies only to register a dummy strategy for the plug-in check.
"""

import base64
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from rangescan import data, pipeline

APP = str(Path(__file__).resolve().parents[2] / "app" / "streamlit_app.py")
RESULTS = pipeline.DEFAULT_OUT
AMOUNT, COST = 10_000, 0.002
FIGURES = ["Trades", "Net profit ($)", "Win rate", "Average return per trade", "Total return", "Max drawdown ($)",
           "Time in market", "Buy-and-hold net profit ($)", "Buy-and-hold average return"]
NAMES = {"trend": "Trend (20/50/200)", "zone": "Zone"}
SPLITS = {"trend": {"Entry period": "period", "Closed or still open": "position"},
          "zone": {"Horizon": "horizon", "Trend at confirmation": "trend", "Period": "period"}}


@pytest.fixture(scope="module")
def bars() -> dict:
    out = {}
    for code in data.load_universe()["asx_code"]:
        cleaned, _, skip = pipeline.load_clean(data.DEFAULT_PRICES_DIR, code)
        if skip is None:
            out[code] = cleaned
    return out


def _frames(trades: list, holds: list):
    return pd.DataFrame(trades), pd.DataFrame(holds)


def zone_expected(bars, stop_tol=1.0, stop_atr=1.0):
    """Every range traded from the day after confirmation with limit orders, a stop and a range-end exit."""
    k = json.loads((RESULTS / "run_summary.json").read_text())["settings"]["tolerance_atr"]
    ranges = pd.read_csv(RESULTS / "ranges.csv", dtype={"asx_code": str}, keep_default_na=False)
    trades, holds = [], []
    for rg in ranges.to_dict("records"):
        b = bars.get(rg["asx_code"])
        if b is None:
            continue
        when = list(b["date"].dt.strftime("%Y-%m-%d"))
        O, H, L, C = (b[col].tolist() for col in ("open", "high", "low", "close"))
        n, start = len(when), when.index(rg["confirmation_date"]) + 1
        if start >= n:
            continue
        brk = when.index(rg["end_date"]) if rg["end_date"] else None
        last = brk if brk is not None else n - 1
        if brk is not None and brk + 1 < n:
            out_day, out_px, out_why = brk + 1, O[brk + 1], "Range end"
        else:
            out_day, out_px, out_why = last, C[last], "Still open"
        tol = rg["tolerance"]
        lo, hi = rg["support"] + tol, rg["resistance"] - tol
        stop = rg["support"] - stop_tol * tol - stop_atr * tol / k
        group = f"{rg['asx_code']}|{rg['horizon']}|{rg['range_no']}"
        holds.append({"group": group, "entry": O[start], "exit": out_px, "days": out_day - start + 1})
        common = {"code": rg["asx_code"], "group": group, "stop": stop, "horizon": rg["horizon"],
                  "trend": rg["trend_at_confirmation"],
                  "period": "Calibration (confirmed before 2025)" if rg["confirmation_date"] <= "2024-12-31"
                  else "Holdout (confirmed from 2025)"}
        held, stopped = None, False
        for day in range(start, last + 1):
            sold = None
            if held is None:
                if stopped or O[day] <= stop:
                    continue
                held = (day, O[day]) if O[day] <= lo else (day, lo) if L[day] <= lo else None
                if held is not None and L[day] <= stop:
                    sold = (stop, "Stop")
            elif O[day] <= stop:
                sold = (O[day], "Gap below stop")
            elif O[day] >= hi:
                sold = (O[day], "Gap above sell level")
            elif L[day] <= stop:
                sold = (stop, "Stop")
            elif H[day] >= hi:
                sold = (hi, "Sell level")
            if sold is not None:
                trades.append({**common, "entry_date": when[held[0]], "entry": held[1], "exit_date": when[day],
                               "exit": sold[0], "why": sold[1], "days": day - held[0] + 1})
                stopped = stopped or sold[1] in ("Stop", "Gap below stop")
                held = None
        if held is not None:
            trades.append({**common, "entry_date": when[held[0]], "entry": held[1], "exit_date": when[out_day],
                           "exit": out_px, "why": out_why, "days": out_day - held[0] + 1})
    return _frames(trades, holds)


def trend_expected(bars, exit_rule="Turns to downtrend"):
    """Buy at the next open after a labelled change into uptrend, sell at the next open after the exit label."""
    trades, holds = [], []
    for code, b in bars.items():
        close = b["close"]
        m20, m50, m200 = (close.rolling(w).mean() for w in (20, 50, 200))
        lab = np.where(m200.isna(), "unlabelled", np.where((m20 > m50) & (m50 > m200), "uptrend",
                                                           np.where((m20 < m50) & (m50 < m200), "downtrend", "sideways")))
        when, O, C = list(b["date"].dt.strftime("%Y-%m-%d")), b["open"].tolist(), close.tolist()
        n = len(when)
        known = [i for i in range(n) if lab[i] != "unlabelled"]
        if not known or known[0] + 1 >= n:
            continue
        holds.append({"group": code, "entry": O[known[0] + 1], "exit": C[-1], "days": n - 1 - known[0]})
        out = (lambda s: s == "downtrend") if exit_rule == "Turns to downtrend" else (lambda s: s != "uptrend")
        buy_day = None
        for day in range(known[0] + 1, n - 1):   # a signal on the last day cannot fill
            if buy_day is None and lab[day] == "uptrend" and lab[day - 1] in ("sideways", "downtrend"):
                buy_day = day + 1
            elif buy_day is not None and day >= buy_day and out(lab[day]):
                trades.append({"code": code, "group": code, "entry_date": when[buy_day], "entry": O[buy_day],
                               "exit_date": when[day + 1], "exit": O[day + 1], "why": "Exit signal",
                               "days": day + 1 - buy_day + 1})
                buy_day = None
        if buy_day is not None:
            trades.append({"code": code, "group": code, "entry_date": when[buy_day], "entry": O[buy_day],
                           "exit_date": when[-1], "exit": C[-1], "why": "Still open", "days": n - 1 - buy_day + 1})
    t, h = _frames(trades, holds)
    t["period"] = np.where(t["entry_date"] <= "2024-12-31", "Entered before 2025", "Entered from 2025")
    t["position"] = np.where(t["why"] == "Still open", "Still open", "Closed")
    t["stop"] = np.nan
    return t, h


def _net(entry, exit_, amount, cost):
    return amount * (np.asarray(exit_, dtype=float) / np.asarray(entry, dtype=float) * (1 - cost) - 1 - cost)


def figures(t: pd.DataFrame, h: pd.DataFrame, amount=AMOUNT, cost=COST) -> dict:
    n = len(t)
    net = pd.Series(_net(t["entry"], t["exit"], amount, cost), index=t.index) if n else pd.Series(dtype=float)
    held = h[h["group"].isin(set(t["group"]))] if n else h.iloc[0:0]
    hold = _net(held["entry"], held["exit"], amount, cost)
    drawdown, peak = 0.0, 0.0
    if n:
        for value in net.groupby(t["exit_date"]).sum().sort_index().cumsum():
            peak = max(peak, value)
            drawdown = max(drawdown, peak - value)
    return {
        "Trades": n, "Net profit ($)": net.sum(), "Win rate": (net > 0).mean() if n else np.nan,
        "Average return per trade": net.mean() / amount if n else np.nan,
        "Total return": net.sum() / (amount * n) if n else np.nan, "Max drawdown ($)": drawdown,
        "Time in market": t["days"].sum() / held["days"].sum() if len(held) else np.nan,
        "Buy-and-hold net profit ($)": hold.sum(),
        "Buy-and-hold average return": hold.sum() / (amount * len(held)) if len(held) else np.nan,
    }


@pytest.fixture()
def app():
    at = AppTest.from_file(APP, default_timeout=180)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def _ok(at):
    assert not at.exception, [e.value for e in at.exception]


def _tables(at) -> list[pd.DataFrame]:
    """The comparison and split tables (not the days-held table or the top and worst performers lists)."""
    return [d.value for d in at.tabs[2].dataframe
            if d.key is None and "Trades" in d.value.columns and "Winners" not in d.value.columns
            and "Code" not in d.value.columns]


def _comparison(at) -> pd.DataFrame:
    [table] = [t for t in _tables(at) if "Strategy" in t.columns]
    return table.set_index("Strategy")


def _splits(at) -> dict:
    return {t.columns[0]: t.set_index(t.columns[0]) for t in _tables(at) if "Strategy" not in t.columns}


def _editors(at, key) -> dict:
    """Each stock's trade table under a strategy, by stock code."""
    prefix = f"bt_{key}_ed_"
    return {d.key[len(prefix):].rsplit("_", 1)[0]: d for d in at.tabs[2].dataframe if d.key and d.key.startswith(prefix)}


def _assert_figures(actual: pd.Series, expected: dict, where=""):
    for name in FIGURES:
        a, e = actual[name], expected[name]
        if pd.isna(e):
            assert pd.isna(a), (where, name)
        else:
            assert a == pytest.approx(e, rel=1e-9, abs=1e-6), (where, name, a, e)


def _assert_strategy(at, key, t, h, counted=None, amount=AMOUNT, cost=COST):
    """The comparison row, every split and every listed trade match the recalculation."""
    _ok(at)
    counted = pd.Series(True, index=t.index) if counted is None else counted
    _assert_figures(_comparison(at).loc[NAMES[key]], figures(t[counted], h, amount, cost), key)
    if at.radio(key="bt_strategy").value != key:
        return
    splits = _splits(at)
    assert list(splits) == list(SPLITS[key])
    for heading, column in SPLITS[key].items():
        table = splits[heading]
        assert list(table.index) == sorted(t[column].unique()), heading
        for value in table.index:
            _assert_figures(table.loc[value], figures(t[counted & (t[column] == value)], h, amount, cost),
                            f"{key} {heading} {value}")
    editors = _editors(at, key)
    assert set(editors) == set(t["code"])
    for code, editor in editors.items():
        shown = editor.value
        want = t[t["code"] == code].sort_values(["entry_date", "group"])
        assert list(shown["Entry date"]) == list(want["entry_date"]), code
        assert list(shown["Exit date"]) == list(want["exit_date"]), code
        assert list(shown["Exit reason"]) == list(want["why"]), code
        assert list(shown["Days held"]) == list(want["days"]), code
        np.testing.assert_allclose(shown["Entry price"], want["entry"], rtol=1e-9)
        np.testing.assert_allclose(shown["Exit price"], want["exit"], rtol=1e-9)
        np.testing.assert_allclose(shown["Net profit ($)"], _net(want["entry"], want["exit"], amount, cost), rtol=1e-9)


def _untick(at, editor, row):
    at.session_state[editor.key] = {"edited_rows": {row: {"Use": False}}, "added_rows": [], "deleted_rows": []}
    at.run()
    _ok(at)


def _row_ids(t, code, rows):
    """Index labels of a stock's trades in the order its table lists them."""
    return list(t[t["code"] == code].sort_values(["entry_date", "group"]).index[rows])


def test_defaults_match_independent_recalculation(app, bars):
    trend_t, trend_h = trend_expected(bars)
    zone_t, zone_h = zone_expected(bars)
    assert list(_comparison(app).index) == ["Trend (20/50/200)", "Zone"]
    assert app.radio(key="bt_strategy").value == "trend"
    _assert_strategy(app, "trend", trend_t, trend_h)
    _assert_strategy(app, "zone", zone_t, zone_h)
    app.radio(key="bt_strategy").set_value("zone").run()
    _assert_strategy(app, "zone", zone_t, zone_h)
    assert len(trend_t) > 500 and len(zone_t) > 50, "both strategies should trade on the current data"


def test_panels_start_collapsed_with_every_switch_and_tick_on(app, bars):
    for key, (t, _) in (("trend", trend_expected(bars)), ("zone", zone_expected(bars))):
        app.radio(key="bt_strategy").set_value(key).run()
        _ok(app)
        panels = [p for p in app.tabs[2].expander if p.label != "Top and worst performers"]
        assert len(panels) == t["code"].nunique()
        assert not any(p.proto.expanded for p in panels)
        toggles = [w for w in app.tabs[2].toggle if w.key.startswith(f"bt_{key}_on_")]
        assert len(toggles) == len(panels) and all(w.value for w in toggles)
        assert all(e.value["Use"].all() for e in _editors(app, key).values())


def test_shared_amount_and_cost_change_every_row(app, bars):
    app.number_input(key="bt_amount").set_value(5000).run()
    app.number_input(key="bt_cost").set_value(0.5).run()
    for key, (t, h) in (("trend", trend_expected(bars)), ("zone", zone_expected(bars))):
        _assert_strategy(app, key, t, h, amount=5000, cost=0.005)


def test_zone_stop_multiples_and_trend_filter(app, bars):
    app.radio(key="bt_strategy").set_value("zone").run()
    app.number_input(key="bt_zone_stop_tol").set_value(0.5).run()
    app.number_input(key="bt_zone_stop_atr").set_value(2.0).run()
    t, h = zone_expected(bars, 0.5, 2.0)
    default, _ = zone_expected(bars)
    assert len(t) != len(default) or not np.allclose(t["exit"], default["exit"])
    _assert_strategy(app, "zone", t, h)
    app.checkbox(key="bt_zone_trend_sideways").uncheck().run()
    # Unticked trends stop counting but their trades stay listed
    _assert_strategy(app, "zone", t, h, counted=t["trend"] != "sideways")


def test_trend_exit_choice(app, bars):
    app.selectbox(key="bt_trend_exit_rule").set_value("Turns sideways or down").run()
    t, h = trend_expected(bars, "Turns sideways or down")
    assert len(t) > len(trend_expected(bars)[0])
    _assert_strategy(app, "trend", t, h)


def test_switching_off_a_stock_and_unticking_a_trade(app, bars):
    t, h = trend_expected(bars)
    codes = t["code"].value_counts()
    off, picked = codes.index[0], codes.index[1]
    app.toggle(key=f"bt_trend_on_{off}").set_value(False).run()
    _untick(app, _editors(app, "trend")[picked], 1)
    counted = (t["code"] != off) & ~t.index.isin(_row_ids(t, picked, [1]))
    _assert_strategy(app, "trend", t, h, counted)


def test_ticks_survive_the_picker_and_reset_with_new_settings(app, bars):
    trend_t, trend_h = trend_expected(bars)
    zone_t, zone_h = zone_expected(bars)
    codes = trend_t["code"].value_counts()
    picked, off = codes.index[0], codes.index[1]
    _untick(app, _editors(app, "trend")[picked], 0)
    app.toggle(key=f"bt_trend_on_{off}").set_value(False).run()
    trend_counted = (trend_t["code"] != off) & ~trend_t.index.isin(_row_ids(trend_t, picked, [0]))

    app.radio(key="bt_strategy").set_value("zone").run()
    zone_code = zone_t["code"].value_counts().index[0]
    _untick(app, _editors(app, "zone")[zone_code], 0)
    zone_counted = ~zone_t.index.isin(_row_ids(zone_t, zone_code, [0]))
    _assert_strategy(app, "zone", zone_t, zone_h, zone_counted)
    _assert_strategy(app, "trend", trend_t, trend_h, trend_counted)   # the hidden strategy's row keeps its ticks

    app.radio(key="bt_strategy").set_value("trend").run()
    assert list(_editors(app, "trend")[picked].value["Use"])[0] is False
    assert app.toggle(key=f"bt_trend_on_{off}").value is False
    _assert_strategy(app, "trend", trend_t, trend_h, trend_counted)

    # New settings: that strategy's ticks reset, its switches stay, the other strategy is untouched
    app.selectbox(key="bt_trend_exit_rule").set_value("Turns sideways or down").run()
    new_t, new_h = trend_expected(bars, "Turns sideways or down")
    assert all(e.value["Use"].all() for e in _editors(app, "trend").values())
    assert app.toggle(key=f"bt_trend_on_{off}").value is False
    _assert_strategy(app, "trend", new_t, new_h, new_t["code"] != off)
    _assert_strategy(app, "zone", zone_t, zone_h, zone_counted)


@pytest.fixture()
def dummy():
    """A strategy registered from outside the app: holds two stocks from their first bar for N days."""
    from rangescan.strategies import REGISTRY, register
    from rangescan.strategies.base import Setting, Strategy, holding_frame, trade_frame

    def simulate(inputs, params):
        days, trades, holds = int(params["hold_days"]), [], []
        for code in sorted(inputs.bars)[:2]:
            b = inputs.bars[code]
            when = b["date"].dt.strftime("%Y-%m-%d")
            row = {"asx_code": code, "group": code, "entry_date": when.iloc[0], "entry_price": float(b["open"].iloc[0]),
                   "exit_date": when.iloc[days], "exit_price": float(b["close"].iloc[days])}
            trades.append({**row, "trade_id": f"{code} #1", "exit_reason": "Held", "days_held": days + 1,
                           "stop": np.nan, "kind": "all"})
            holds.append({**row, "available_days": days + 1})
        return trade_frame(trades, ["kind"]), holding_frame(holds)

    register(Strategy(key="dummy", name="Dummy hold", simulate=simulate,
                      settings=(Setting("hold_days", "Days to hold", 10.0, min_value=1.0, max_value=50.0, step=1.0),),
                      splits=(("kind", "Kind"),)))
    yield
    REGISTRY.pop("dummy", None)


def _dummy_expected(bars, days):
    rows = []
    for code in sorted(bars)[:2]:
        b = bars[code]
        rows.append({"code": code, "group": code, "entry": b["open"].iloc[0], "exit": b["close"].iloc[days],
                     "exit_date": b["date"].iloc[days].strftime("%Y-%m-%d"), "days": days + 1})
    t = pd.DataFrame(rows)
    return t, t[["group", "entry", "exit", "days"]]


def test_a_registered_strategy_plugs_in(dummy, bars):
    at = AppTest.from_file(APP, default_timeout=180)
    at.run()
    _ok(at)
    assert list(_comparison(at).index) == ["Trend (20/50/200)", "Zone", "Dummy hold"]
    _assert_figures(_comparison(at).loc["Dummy hold"], figures(*_dummy_expected(bars, 10)))
    at.radio(key="bt_strategy").set_value("dummy").run()
    _ok(at)
    assert at.number_input(key="bt_dummy_hold_days").value == 10.0
    assert list(_splits(at)) == ["Kind"]
    at.number_input(key="bt_dummy_hold_days").set_value(20.0).run()
    _ok(at)
    _assert_figures(_comparison(at).loc["Dummy hold"], figures(*_dummy_expected(bars, 20)))
    _assert_figures(_splits(at)["Kind"].loc["all"], figures(*_dummy_expected(bars, 20)))


def _values(field) -> np.ndarray:
    """Plotly serialises numeric arrays either as lists or as base64 typed arrays."""
    if isinstance(field, dict) and "bdata" in field:
        return np.frombuffer(base64.b64decode(field["bdata"]), dtype=np.dtype(field["dtype"]))
    return np.asarray([np.nan if v is None else v for v in field], dtype=float)


def _traces(at, name):
    [chart] = [c for c in at.get("plotly_chart") if c.proto.id.endswith("bt_chart")]
    return [t for t in json.loads(chart.proto.spec)["data"] if t.get("name") == name]


def test_chart_marks_each_trade(app, bars):
    for key, (t, _) in (("trend", trend_expected(bars)), ("zone", zone_expected(bars))):
        app.radio(key="bt_strategy").set_value(key).run()
        code = t["code"].value_counts().index[0]
        app.selectbox(key=f"bt_{key}_stock").set_value(code).run()
        _ok(app)
        want = t[t["code"] == code].sort_values(["entry_date", "group"])
        [buy], [sell] = _traces(app, "Buy"), _traces(app, "Sell")
        assert list(pd.to_datetime(buy["x"])) == list(pd.to_datetime(want["entry_date"])), key
        assert list(pd.to_datetime(sell["x"])) == list(pd.to_datetime(want["exit_date"])), key
        np.testing.assert_allclose(_values(buy["y"]), want["entry"], rtol=1e-9)
        np.testing.assert_allclose(_values(sell["y"]), want["exit"], rtol=1e-9)
        stops = _traces(app, "Stop")
        if key == "zone":
            levels = np.array([_values(s["y"]) for s in stops])
            np.testing.assert_allclose(levels, np.repeat(want["stop"].to_numpy()[:, None], 2, axis=1), rtol=1e-9)
        else:
            assert not stops


def _days_table(at, key) -> pd.DataFrame:
    assert at.radio(key="bt_strategy").value == key
    [table] = [d.value for d in at.tabs[2].dataframe if "Winners" in d.value.columns]
    return table


def _expected_days(t, counted, amount=AMOUNT, cost=COST):
    """Winners and losers per (low, high] bin of days held, recalculated from the expected trades."""
    t = t[counted]
    net = _net(t["entry"], t["exit"], amount, cost)
    days = t["days"].to_numpy()
    step = next(s for s in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000) if s >= days.max() / 25)
    rows = []
    for low in range(0, int(np.ceil(days.max() / step)) * step, step):
        here = (days > low) & (days <= low + step)
        rows.append((f"{low + 1} to {low + step}", int(here.sum()), int((net[here] > 0).sum())))
    return rows


@pytest.mark.parametrize("key", ["trend", "zone"])
def test_days_held_table_matches_independent_recalculation(app, bars, key):
    t, _ = trend_expected(bars) if key == "trend" else zone_expected(bars)
    app.radio(key="bt_strategy").set_value(key).run()
    _ok(app)
    shown = _days_table(app, key)
    want = _expected_days(t, pd.Series(True, index=t.index))
    assert list(shown["Days held"]) == [w[0] for w in want]
    assert list(shown["Trades"]) == [w[1] for w in want]
    assert list(shown["Winners"]) == [w[2] for w in want]
    assert (shown["Winners"] + shown["Losers"]).sum() == len(t)
    # Trend's winners are held far longer than its losers: the pattern this section exists to show
    if key == "trend":
        net = _net(t["entry"], t["exit"], AMOUNT, COST)
        assert t.loc[net > 0, "days"].median() > 2 * t.loc[net <= 0, "days"].median()


def test_days_held_table_follows_switched_off_stocks(app, bars):
    t, _ = trend_expected(bars)
    off = t["code"].value_counts().index[0]
    app.toggle(key=f"bt_trend_on_{off}").set_value(False).run()
    _ok(app)
    shown = _days_table(app, "trend")
    want = _expected_days(t, t["code"] != off)
    assert list(shown["Trades"]) == [w[1] for w in want]
    assert list(shown["Winners"]) == [w[2] for w in want]


def test_clicking_the_backtest_chart_places_markers_of_its_own(app):
    app.session_state["bt_chart"] = {"selection": {"points": [{"x": "2025-06-12", "curve_number": 0, "point_index": 0}],
                                                   "point_indices": [0], "box": [], "lasso": []}}
    app.run()
    _ok(app)
    assert len(app.session_state["bt_markers"]) == 1
    assert "markers" not in app.session_state or not app.session_state["markers"]      # the screener's own list
    [chart] = [c for c in app.get("plotly_chart") if c.proto.id.endswith("bt_chart")]
    layout = json.loads(chart.proto.spec)["layout"]
    lines = [s for s in layout["shapes"] if s["line"]["color"] == "#212121"]
    assert sorted(s["xref"] for s in lines) == ["x", "x2", "x3"]
    # The trade markers are still there
    names = {t.get("name") for t in json.loads(chart.proto.spec)["data"]}
    assert {"Buy", "Sell"} <= names
