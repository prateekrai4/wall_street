"""C-003, C-004, C-005: the Live watchlist tab against the price cache and results.

Expected rows are recalculated here with their own pandas code; this module
never imports rangescan.watchlist.
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from rangescan import data, pipeline

APP = str(Path(__file__).resolve().parents[2] / "app" / "streamlit_app.py")
TABLES = ("wl_near_high", "wl_near_low", "wl_trend_changes", "wl_alerts", "wl_intact")   # wl_alerts: Range Alerts
PROMPT = "Click a row in any table above"


def _labels(close: pd.Series) -> np.ndarray:
    m20, m50, m200 = (close.rolling(w).mean() for w in (20, 50, 200))
    up = (m20 > m50) & (m50 > m200)
    down = (m20 < m50) & (m50 < m200)
    return np.where(m200.isna(), "unlabelled", np.where(up, "uptrend", np.where(down, "downtrend", "sideways")))


@pytest.fixture(scope="module")
def expected() -> pd.DataFrame:
    rows = []
    for code in data.load_universe()["asx_code"]:
        bars, _, skip = pipeline.load_clean(data.DEFAULT_PRICES_DIR, code)
        if skip:
            continue
        close = bars["close"].iloc[-1]
        high = bars["high"].rolling(250, min_periods=1).max().iloc[-1]
        low = bars["low"].rolling(250, min_periods=1).min().iloc[-1]
        labels = _labels(bars["close"])
        entered = np.flatnonzero((labels[1:] != labels[:-1]) & np.isin(labels[1:], ["uptrend", "downtrend"])) + 1
        rows.append({
            "code": code, "date": bars["date"].iloc[-1].strftime("%Y-%m-%d"),
            "from_high": close / high - 1, "from_low": close / low - 1,
            "days_ago": len(labels) - 1 - entered[-1] if len(entered) else np.inf,
        })
    return pd.DataFrame(rows)


@pytest.fixture(scope="module")
def all_ranges() -> pd.DataFrame:
    """Every range with conf_age and end_age: trading days before its stock's last bar."""
    ranges = pd.read_csv(pipeline.DEFAULT_OUT / "ranges.csv", dtype={"asx_code": str}, keep_default_na=False)
    conf_age, end_age = [], []
    calendars = {}
    for r in ranges.itertuples():
        if r.asx_code not in calendars:
            bars, _, _ = pipeline.load_clean(data.DEFAULT_PRICES_DIR, r.asx_code)
            calendars[r.asx_code] = list(bars["date"].dt.strftime("%Y-%m-%d"))
        days = calendars[r.asx_code]
        conf_age.append(len(days) - 1 - days.index(r.confirmation_date))
        end_age.append(len(days) - 1 - days.index(r.end_date) if r.end_date else np.inf)
    return ranges.assign(conf_age=conf_age, end_age=end_age)


@pytest.fixture(scope="module")
def open_ranges(all_ranges) -> pd.DataFrame:
    return all_ranges[all_ranges["status"] == "open"]


@pytest.fixture()
def app():
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def _table(at, key) -> pd.DataFrame:
    [table] = [d for d in at.dataframe if d.key == key]
    return table.value


def _codes(at, key) -> set:
    return set(_table(at, key)["Code"])


def _intact(at) -> set:
    table = _table(at, "wl_intact")
    return set(zip(table["Code"], table["Horizon"], table["Confirmed"]))


def _expected_sets(expected, all_ranges, closeness=0.02, alert_days=5, recent_days=None, broken_days=None):
    ranges = all_ranges[(all_ranges["status"] == "open")
                        | ((all_ranges["end_age"] < broken_days) if broken_days else False)]
    if recent_days is not None:
        ranges = ranges[ranges["conf_age"] < recent_days]
    return {
        "wl_near_high": set(expected.loc[expected["from_high"] >= -closeness, "code"]),
        "wl_near_low": set(expected.loc[expected["from_low"] <= closeness, "code"]),
        "wl_alerts": set(expected.loc[expected["days_ago"] < alert_days, "code"]),
        "intact": set(zip(ranges["asx_code"], ranges["horizon"], ranges["confirmation_date"])),
    }


def _assert_tables(at, want):
    assert not at.exception, [e.value for e in at.exception]
    for key in ("wl_near_high", "wl_near_low", "wl_alerts"):
        assert _codes(at, key) == want[key], key
    assert _intact(at) == want["intact"]


def test_defaults_match_independent_recalculation(app, expected, all_ranges):
    tab = app.tabs[1]
    assert [s.value for s in tab.subheader][0] == f"Prices as of {expected['date'].max()}"
    want = _expected_sets(expected, all_ranges)
    _assert_tables(app, want)
    assert all(want[k] for k in want), "every section should have rows on the current data"
    assert set(_table(app, "wl_intact")["Status"]) == {"Open"}


PANELS = {"Near 52-week high": "wl_near_high", "Near 52-week low": "wl_near_low",
          "Trend Alerts": "wl_trend_changes", "Range Alerts": "wl_alerts", "Current Detected Ranges": "wl_intact"}


def test_sections_sit_in_collapsible_panels(app):
    panels = {e.label: e for e in app.tabs[1].expander}
    assert list(panels) == ["52 wk AVG", "Near 52-week high", "Near 52-week low", "Trend Alerts", "Range Alerts",
                            "Current Detected Ranges"]
    assert all(p.proto.expanded for p in panels.values())   # open by default
    outer = panels["52 wk AVG"]
    # High and low are stacked panels of their own inside 52 wk AVG, not side-by-side columns
    assert [e.label for e in outer.expander] == ["Near 52-week high", "Near 52-week low"]
    assert not any(c.expander for c in outer.columns)
    for label, key in PANELS.items():
        assert [d.key for d in panels[label].dataframe] == [key], label
    assert [s.key for s in outer.slider] == ["wl_closeness"]
    assert [s.key for s in panels["Trend Alerts"].slider] == ["wl_trend_days"]
    assert [s.key for s in panels["Range Alerts"].slider] == ["wl_alert_days"]
    ranges_panel = panels["Current Detected Ranges"]
    assert [t.key for t in ranges_panel.toggle] == ["wl_recent", "wl_broken"]
    assert [n.key for n in ranges_panel.number_input] == ["wl_recent_days", "wl_broken_days"]


def test_controls_change_the_rows(app, expected, all_ranges):
    default = _expected_sets(expected, all_ranges)
    app.slider(key="wl_closeness").set_value(5.0).run()
    wider = _expected_sets(expected, all_ranges, closeness=0.05)
    _assert_tables(app, wider)
    assert wider["wl_near_high"] > default["wl_near_high"]

    app.slider(key="wl_closeness").set_value(2.0).run()
    for days in (1, 20):
        app.slider(key="wl_alert_days").set_value(days).run()
        _assert_tables(app, _expected_sets(expected, all_ranges, alert_days=days))
    assert _codes(app, "wl_alerts") != default["wl_alerts"]

    app.slider(key="wl_alert_days").set_value(5).run()
    app.toggle(key="wl_recent").set_value(True).run()
    for days in (10, 100):
        app.number_input(key="wl_recent_days").set_value(days).run()
        _assert_tables(app, _expected_sets(expected, all_ranges, recent_days=days))
    app.number_input(key="wl_recent_days").set_value(10).run()
    assert _intact(app) != default["intact"]


def test_recent_breakouts_toggle_adds_broken_ranges(app, expected, all_ranges):
    app.toggle(key="wl_broken").set_value(True).run()
    with_broken = _expected_sets(expected, all_ranges, broken_days=60)
    _assert_tables(app, with_broken)
    assert with_broken["intact"] > _expected_sets(expected, all_ranges)["intact"], "default window adds breakouts"
    table = _table(app, "wl_intact")
    broken = table[table["Status"] != "Open"]
    assert set(broken["Status"]) <= {"Broke up", "Broke down"} and broken["Broke out"].notna().all()

    for days in (5, 200):
        app.number_input(key="wl_broken_days").set_value(days).run()
        _assert_tables(app, _expected_sets(expected, all_ranges, broken_days=days))
    # Both windows together: open or recently broken, and recently confirmed
    app.toggle(key="wl_recent").set_value(True).run()
    app.number_input(key="wl_recent_days").set_value(100).run()
    _assert_tables(app, _expected_sets(expected, all_ranges, recent_days=100, broken_days=200))


NEAR = 5
STATUS = {"open": "Open", "broken_up": "Broke up", "broken_down": "Broke down"}


def _expected_alert_range(code, days_ago, all_ranges):
    """The breakout closest to the trend entry within NEAR days, else the latest open
    range, else the latest breakout."""
    mine = all_ranges[all_ranges["asx_code"] == code]
    gap = (mine["end_age"] - days_ago).abs()
    if (gap <= NEAR).any():
        return mine.loc[gap.idxmin()], True
    if (mine["status"] == "open").any():
        open_ = mine[mine["status"] == "open"]
        return open_.loc[open_["conf_age"].idxmin()], False
    if len(mine):
        return mine.loc[mine["end_age"].idxmin()], False
    return None, False


def test_trend_alerts_show_the_linked_range(app, all_ranges):
    app.slider(key="wl_alert_days").set_value(20).run()
    assert not app.exception
    rows = _table(app, "wl_alerts").to_dict("records")
    for row in rows:
        r, linked = _expected_alert_range(row["Code"], row["Trading days ago"], all_ranges)
        if r is None:
            assert pd.isna(row["Range status"]) and row["Breakout near entry"] == "", row["Code"]
            continue
        assert row["Range status"] == STATUS[r["status"]], row["Code"]
        assert (row["Range"], row["Range confirmed"]) == (r["horizon"], r["confirmation_date"]), row["Code"]
        assert (row["Support"], row["Resistance"]) == pytest.approx((r["support"], r["resistance"])), row["Code"]
        assert row["Breakout near entry"] == (r["breakout_direction"].capitalize() if linked else ""), row["Code"]
        if r["status"] == "open":
            assert pd.isna(row["Broke out"]), row["Code"]
        else:
            assert row["Broke out"] == r["end_date"], row["Code"]
    statuses = {row["Range status"] for row in rows}
    assert "Open" in statuses and statuses & {"Broke up", "Broke down"}, "current data has both kinds"
    assert any(row["Breakout near entry"] for row in rows), "current data has a breakout next to a trend entry"


def _select(at, key, row=0):
    at.session_state[key] = {"selection": {"rows": [row], "columns": [], "cells": []}}
    at.run()
    assert not at.exception, [e.value for e in at.exception]


def _chart_names(at) -> set:
    [chart] = [c for c in at.get("plotly_chart") if c.proto.id.endswith("wl_chart")]
    return {t.get("name") for t in json.loads(chart.proto.spec)["data"]}


def _chart_title(at) -> str:
    return [s.value for s in at.tabs[1].subheader][-1]


def test_prompt_before_any_click(app):
    assert any(i.value.startswith(PROMPT) for i in app.tabs[1].info)
    assert not [c for c in app.get("plotly_chart") if c.proto.id.endswith("wl_chart")]


def test_clicking_a_row_in_each_table_shows_its_chart(app):
    for key in TABLES:
        code = _table(app, key)["Code"].iloc[0]
        _select(app, key)
        assert _chart_title(app).startswith(f"{code} - "), key
        assert code in _chart_names(app), key
        assert not any(i.value.startswith(PROMPT) for i in app.tabs[1].info)
    # The intact-ranges stock has ranges, so its chart draws their levels
    assert {"Support", "Resistance", "Support touch", "Resistance touch"} <= _chart_names(app)


def test_latest_click_in_another_table_replaces_the_stock(app):
    first = _table(app, "wl_near_high")["Code"].iloc[0]
    _select(app, "wl_near_high")
    assert _chart_title(app).startswith(f"{first} - ")
    second = _table(app, "wl_near_low")["Code"].iloc[0]
    assert second != first
    _select(app, "wl_near_low")
    assert _chart_title(app).startswith(f"{second} - ")
    app.run()   # no new click: the selection stays
    assert _chart_title(app).startswith(f"{second} - ")


WEEK52_HIGH, WEEK52_LOW = "52-week high", "52-week low"


def _chart_traces(at) -> dict:
    [chart] = [c for c in at.get("plotly_chart") if c.proto.id.endswith("wl_chart")]
    return {t.get("name"): t for t in json.loads(chart.proto.spec)["data"]}


def test_best_fit_lines_toggle_on_the_chart_from_every_table(app):
    for key in TABLES:
        _select(app, key)
        assert not [n for n in _chart_names(app) if "best fit" in str(n)], f"{key}: on by default"
        app.checkbox(key="wl_fit6").set_value(True).run()
        app.checkbox(key="wl_fit12").set_value(True).run()
        assert not app.exception, [e.value for e in app.exception]
        names = [str(n) for n in _chart_names(app)]
        assert any(n.startswith("6 months best fit") for n in names), key
        assert any(n.startswith("12 months best fit") for n in names), key
        app.checkbox(key="wl_fit6").set_value(False).run()
        app.checkbox(key="wl_fit12").set_value(False).run()
        assert not [n for n in _chart_names(app) if "best fit" in str(n)], f"{key}: still drawn after turning off"


def test_current_trend_is_the_name_everywhere_and_matches_the_screener(app):
    screener = app.dataframe[0].value.set_index("Code")["Current Trend"]
    for key in ("wl_near_high", "wl_near_low", "wl_alerts"):
        table = _table(app, key)
        assert "Current Trend" in table.columns, key
        assert not {"Trend", "Trend now"} & set(table.columns), key
        assert dict(zip(table["Code"], table["Current Trend"])) == {c: screener[c] for c in table["Code"]}, key


@pytest.fixture(scope="module")
def labels_by_code() -> dict:
    """Own 20/50/200 trend labels for every stock the pipeline can process."""
    out = {}
    for code in data.load_universe()["asx_code"]:
        bars, _, skip = pipeline.load_clean(data.DEFAULT_PRICES_DIR, code)
        if not skip:
            out[code] = _labels(bars["close"])
    return out


def _expected_trend_changes(labels_by_code, days) -> dict:
    out = {}
    for code, labels in labels_by_code.items():
        now, then = labels[-1], labels[-1 - days]
        if now != then and "unlabelled" not in (now, then):
            out[code] = (then, now)
    return out


def test_trend_alerts_list_stocks_whose_trend_changed_from_n_days_ago(app, labels_by_code):
    slider = app.slider(key="wl_trend_days")
    assert (slider.value, slider.min, slider.max) == (5, 1, 60)
    for days in (5, 1, 20, 60):
        app.slider(key="wl_trend_days").set_value(days).run()
        assert not app.exception, [e.value for e in app.exception]
        table = _table(app, "wl_trend_changes")
        want = _expected_trend_changes(labels_by_code, days)
        unit = "day" if days == 1 else "days"
        assert list(table.columns) == ["Code", "Company", f"Trend {days} trading {unit} ago", "Current Trend",
                                       "Last close"], days
        got = {c: (then, now) for c, then, now in zip(table["Code"], table.iloc[:, 2], table["Current Trend"])}
        assert got == want, days
        assert len(table) == len(want) > 0, days
    # Moves to or from sideways count, and so do reversals
    moves = {m for m in _expected_trend_changes(labels_by_code, 60).values()}
    assert {("sideways", "uptrend"), ("uptrend", "sideways"), ("downtrend", "sideways")} <= moves


def test_range_alerts_is_the_old_trend_alerts_panel_unchanged(app, expected, all_ranges):
    _assert_tables(app, _expected_sets(expected, all_ranges))   # same rows as before, now under Range Alerts
    table = _table(app, "wl_alerts")
    assert {"New trend", "Entered", "Trading days ago", "Previous trend", "Current Trend", "Breakout near entry",
            "Range", "Support", "Resistance"} <= set(table.columns)
    panel = {e.label: e for e in app.tabs[1].expander}["Range Alerts"]
    assert any("Range columns" in c.value for c in panel.caption)


def test_52_week_levels_are_a_toggle_on_the_chart_from_every_table(app):
    for key in TABLES:
        code = _table(app, key)["Code"].iloc[0]
        _select(app, key)
        assert not {WEEK52_HIGH, WEEK52_LOW} & set(_chart_traces(app)), f"{key}: on by default"
        app.checkbox(key="wl_wk52").set_value(True).run()
        assert not app.exception, [e.value for e in app.exception]
        bars, _, _ = pipeline.load_clean(data.DEFAULT_PRICES_DIR, code)
        window = bars.iloc[-250:]
        traces = _chart_traces(app)
        assert {WEEK52_HIGH, WEEK52_LOW} <= set(traces), key
        for name, level in ((WEEK52_HIGH, window["high"].max()), (WEEK52_LOW, window["low"].min())):
            assert traces[name]["y"] == pytest.approx([level, level]), (key, name)
            start, end = (pd.Timestamp(x) for x in traces[name]["x"])
            assert (start, end) == (window["date"].iloc[0], window["date"].iloc[-1]), (key, name)
        app.checkbox(key="wl_wk52").set_value(False).run()
        assert not {WEEK52_HIGH, WEEK52_LOW} & set(_chart_traces(app)), f"{key}: still drawn after turning off"


def test_clicking_the_watchlist_chart_places_markers_of_its_own(app):
    _select(app, "wl_near_high")
    [chart] = [c for c in app.get("plotly_chart") if c.proto.id.endswith("wl_chart")]
    assert json.loads(chart.proto.spec)["layout"]["xaxis3"]["showticklabels"] is True
    app.session_state["wl_chart"] = {"selection": {"points": [{"x": "2025-06-12", "curve_number": 0, "point_index": 0}],
                                                   "point_indices": [0], "box": [], "lasso": []}}
    app.run()
    assert not app.exception, [e.value for e in app.exception]
    assert len(app.session_state["wl_markers"]) == 1
    assert "markers" not in app.session_state or not app.session_state["markers"]      # the screener's own list
    [chart] = [c for c in app.get("plotly_chart") if c.proto.id.endswith("wl_chart")]
    lines = [s for s in json.loads(chart.proto.spec)["layout"]["shapes"] if s["line"]["color"] == "#212121"]
    assert sorted(s["xref"] for s in lines) == ["x", "x2", "x3"]
