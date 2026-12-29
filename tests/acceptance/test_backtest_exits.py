"""Stop-loss and take-profit exits and the top and worst performers panel in the Strategy backtest tab.

Every listed trade is replayed against the price bars with the rules restated here: each day before
the exit must not have reached a level, and the exit day must give exactly the listed reason and fill
(the level, or the open after a gap; the stop when a day reaches both; only a stop on the entry day).
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from rangescan import data, pipeline

APP = str(Path(__file__).resolve().parents[2] / "app" / "streamlit_app.py")
RESULTS = pipeline.DEFAULT_OUT
OPEN_SALES = {"Exit signal", "Range end"}        # sold at the open before any level is checked
NAMES = {"Entry date": "entry_date", "Entry price": "entry", "Exit date": "exit_date", "Exit price": "exit",
         "Exit reason": "why", "Net profit ($)": "net", "Range": "range", "Trend at confirmation": "trend"}


@pytest.fixture()
def app():
    at = AppTest.from_file(APP, default_timeout=180)
    return _ok(at.run())


@pytest.fixture(scope="module")
def bars() -> dict:
    out = {}
    for code in data.load_universe()["asx_code"]:
        cleaned, _, skip = pipeline.load_clean(data.DEFAULT_PRICES_DIR, code)
        if skip is None:
            out[code] = cleaned.assign(day=cleaned["date"].dt.strftime("%Y-%m-%d")).set_index("day")
    return out


@pytest.fixture(scope="module")
def zone_levels() -> dict:
    """(code, range label) -> (Zone's stop, sell level) with the default stop settings."""
    ranges = pd.read_csv(RESULTS / "ranges.csv", dtype={"asx_code": str}, keep_default_na=False)
    tol_atr = float(json.loads((RESULTS / "run_summary.json").read_text())["settings"]["tolerance_atr"])
    return {(r.asx_code, f"{r.horizon} {r.range_no}"):
            (r.support - r.tolerance - r.tolerance / tol_atr, r.resistance - r.tolerance)
            for r in ranges.itertuples(index=False)}


def _ok(at):
    assert not at.exception, [e.value for e in at.exception]
    return at


def _trades(at, key) -> pd.DataFrame:
    """Every trade listed in the open strategy's stock panels, with its stock code and Use tick."""
    prefix = f"bt_{key}_ed_"
    frames = [d.value.assign(code=d.key[len(prefix):].rsplit("_", 1)[0]) for d in at.tabs[2].dataframe
              if d.key and d.key.startswith(prefix)]
    return pd.concat(frames, ignore_index=True).rename(columns=NAMES)


def _set_exits(at, key, loss=None, profit=None):
    at.number_input(key=f"bt_{key}_stop_loss_pct").set_value(loss)
    at.number_input(key=f"bt_{key}_take_profit_pct").set_value(profit)
    return _ok(at.run())


def _comparison(at) -> pd.DataFrame:
    [table] = [d.value for d in at.tabs[2].dataframe if d.key is None and "Strategy" in d.value.columns]
    return table.set_index("Strategy")


def _day_exit(bar, stop, take, entry_day):
    """The rule restated: (kind, price) for a day's bar, kind in stop/gap_stop/take/gap_take, or None."""
    if not entry_day:
        if stop is not None and bar["open"] <= stop:
            return "gap_stop", bar["open"]
        if take is not None and bar["open"] >= take:
            return "gap_take", bar["open"]
    if stop is not None and bar["low"] <= stop:
        return "stop", stop
    if not entry_day and take is not None and bar["high"] >= take:
        return "take", take
    return None


def _replay(t, bars, stop, take, stop_names, take_names):
    """Check one trade against its bars. stop_names/take_names: (level reason, gap reason)."""
    b = bars[t.code].loc[str(t.entry_date)[:10]:str(t.exit_date)[:10]]
    # A trade still open must never have reached a level; any other trade only before its exit day
    checked = b if t.why == "Still open" else b.iloc[:-1]
    for i, (day, bar) in enumerate(checked.iterrows()):
        assert _day_exit(bar, stop, take, i == 0) is None, (t.code, t.entry_date, day, t.why, "exit reached earlier")
    if t.why in OPEN_SALES or t.why == "Still open":
        return
    kind, price = _day_exit(b.iloc[-1], stop, take, len(b) == 1)
    expected = {"stop": stop_names[0], "gap_stop": stop_names[1], "take": take_names[0], "gap_take": take_names[1]}
    assert t.why == expected[kind], (t.code, t.entry_date, t.why, kind)
    assert t.exit == pytest.approx(price, rel=1e-9), (t.code, t.entry_date, t.why)


def test_exit_fields_start_empty_and_keep_their_values_across_strategies(app):
    for key in ("trend", "zone"):
        app.radio(key="bt_strategy").set_value(key).run()
        _ok(app)
        assert app.number_input(key=f"bt_{key}_stop_loss_pct").value is None
        assert app.number_input(key=f"bt_{key}_take_profit_pct").value is None
    app.radio(key="bt_strategy").set_value("trend").run()
    _set_exits(app, "trend", loss=5.0)
    trades = _trades(app, "trend")
    app.radio(key="bt_strategy").set_value("zone").run()
    app.radio(key="bt_strategy").set_value("trend").run()
    _ok(app)
    assert app.number_input(key="bt_trend_stop_loss_pct").value == 5.0
    assert app.number_input(key="bt_trend_take_profit_pct").value is None
    pd.testing.assert_frame_equal(_trades(app, "trend"), trades)


def test_trend_exits_follow_the_bars_and_feed_every_figure(app, bars):
    before, zone_before = _comparison(app).loc["Trend (20/50/200)"], _comparison(app).loc["Zone"]
    _set_exits(app, "trend", loss=5.0, profit=10.0)
    trades = _trades(app, "trend")
    assert {"Stop-loss", "Take-profit", "Gap below stop-loss", "Exit signal", "Still open"} <= set(trades["why"])
    for t in trades.itertuples(index=False):
        _replay(t, bars, t.entry * 0.95, t.entry * 1.10, ("Stop-loss", "Gap below stop-loss"),
                ("Take-profit", "Gap above take-profit"))
    after = _comparison(app).loc["Trend (20/50/200)"]
    assert after["Trades"] == len(trades) and after["Trades"] != before["Trades"]
    assert after["Net profit ($)"] == pytest.approx(trades["net"].sum(), rel=1e-9)
    pd.testing.assert_series_equal(_comparison(app).loc["Zone"], zone_before)   # each strategy keeps its own exits
    _set_exits(app, "trend")                                           # empty again: back to the trend exit only
    pd.testing.assert_series_equal(_comparison(app).loc["Trend (20/50/200)"], before)


def test_zone_exits_combine_with_its_own_levels(app, bars, zone_levels):
    app.radio(key="bt_strategy").set_value("zone").run()
    default_zone = _comparison(_ok(app)).loc["Zone"]
    trend_row = _comparison(app).loc["Trend (20/50/200)"]
    loss_pct, profit_pct = 2.0, 3.0
    _set_exits(app, "zone", loss=loss_pct, profit=profit_pct)
    trades = _trades(app, "zone")
    assert {"Stop-loss", "Take-profit"} <= set(trades["why"])
    for t in trades.itertuples(index=False):
        own_stop, sell = zone_levels[(t.code, t.range)]
        loss, profit = t.entry * (1 - loss_pct / 100), t.entry * (1 + profit_pct / 100)
        stop_names = ("Stop-loss", "Gap below stop-loss") if loss > own_stop else ("Stop", "Gap below stop")
        take_names = ("Take-profit", "Gap above take-profit") if profit < sell else ("Sell level",
                                                                                     "Gap above sell level")
        _replay(t, bars, max(own_stop, loss), min(sell, profit), stop_names, take_names)
    # A day that traded through Zone's own stop ends its range, whichever stop the exit was credited to
    for (code, label), group in trades.groupby(["code", "range"]):
        own_stop = zone_levels[(code, label)][0]
        group = group.sort_values("entry_date")
        broke = [bars[code].loc[str(x)[:10], "low"] <= own_stop for x in group["exit_date"]]
        assert not any(broke[:-1]), (code, label, "traded again after support broke")
    after = _comparison(app).loc["Zone"]
    assert after["Trades"] != default_zone["Trades"] and after["Net profit ($)"] != default_zone["Net profit ($)"]
    pd.testing.assert_series_equal(_comparison(app).loc["Trend (20/50/200)"], trend_row)


def _performers(at) -> tuple[pd.DataFrame, pd.DataFrame]:
    top, worst = [d.value for d in at.tabs[2].dataframe if d.key is None and "Code" in d.value.columns]
    return top, worst


def _assert_lists(at, trades: pd.DataFrame, counted: pd.Series, n: int):
    """The lists equal each stock's summed net profit over its counted trades; ties in code order."""
    per_stock = trades[counted].groupby("code")["net"].sum().sort_index()
    top_want = per_stock.sort_values(ascending=False, kind="stable").head(n)
    worst_want = per_stock.sort_values(kind="stable").head(n)
    top, worst = _performers(at)
    assert list(top["Code"]) == list(top_want.index) and list(worst["Code"]) == list(worst_want.index)
    np.testing.assert_allclose(top["Net profit ($)"], top_want, rtol=1e-9)
    np.testing.assert_allclose(worst["Net profit ($)"], worst_want, rtol=1e-9)
    counts = trades[counted].groupby("code").size()
    assert list(top["Trades"]) == list(counts[top_want.index])


def test_top_and_worst_performers_follow_ticks_switches_filters_and_exits(app):
    [panel] = [e for e in app.tabs[2].expander if e.label == "Top and worst performers"]
    assert not panel.proto.expanded and app.slider(key="bt_top_n").value == 5
    trades = _trades(app, "trend")
    _assert_lists(app, trades, trades["Use"], 5)
    assert list(_performers(app)[0].columns) == ["Code", "Company", "Trades", "Net profit ($)", "Win rate",
                                                 "Average return per trade"]

    app.slider(key="bt_top_n").set_value(3).run()
    _assert_lists(_ok(app), trades, trades["Use"], 3)

    _set_exits(app, "trend", loss=5.0, profit=10.0)                   # exits
    trades = _trades(app, "trend")
    _assert_lists(app, trades, trades["Use"], 3)

    best = _performers(app)[0]["Code"].iloc[0]                         # untick the best stock's first trade
    [editor] = [d for d in app.tabs[2].dataframe if d.key and d.key.startswith(f"bt_trend_ed_{best}_")]
    app.session_state[editor.key] = {"edited_rows": {0: {"Use": False}}, "added_rows": [], "deleted_rows": []}
    _ok(app.run())
    trades = _trades(_ok(app.run()), "trend")   # a table shows its ticks from the run after the edit
    assert not trades["Use"].all()
    _assert_lists(app, trades, trades["Use"], 3)

    app.toggle(key=f"bt_trend_on_{best}").set_value(False).run()       # switch the stock off
    trades = _trades(_ok(app), "trend")
    _assert_lists(app, trades, trades["Use"] & (trades["code"] != best), 3)

    app.radio(key="bt_strategy").set_value("zone").run()               # a filter (Zone's trend at confirmation)
    app.checkbox(key="bt_zone_trend_sideways").uncheck().run()
    trades = _trades(_ok(app), "zone")
    _assert_lists(app, trades, trades["Use"] & (trades["trend"] != "sideways"), 3)


def test_the_slider_keeps_its_value_when_nothing_counts(app):
    app.slider(key="bt_top_n").set_value(7).run()
    app.radio(key="bt_strategy").set_value("zone").run()
    for value in ("uptrend", "downtrend", "sideways", "unlabelled"):
        app.checkbox(key=f"bt_zone_trend_{value}").uncheck()
    _ok(app.run())
    assert any("No trades count" in i.value for i in app.tabs[2].info)
    app.checkbox(key="bt_zone_trend_sideways").check().run()
    assert app.slider(key="bt_top_n").value == 7
