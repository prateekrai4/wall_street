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
TABLES = ("wl_near_high", "wl_near_low", "wl_alerts", "wl_intact")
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
def open_ranges() -> pd.DataFrame:
    ranges = pd.read_csv(pipeline.DEFAULT_OUT / "ranges.csv", dtype={"asx_code": str}, keep_default_na=False)
    return ranges[ranges["status"] == "open"]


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
    return set(zip(_table(at, "wl_intact")["Code"], _table(at, "wl_intact")["Horizon"]))


def _expected_sets(expected, open_ranges, closeness=0.02, alert_days=5, recent_days=None):
    ranges = open_ranges if recent_days is None else open_ranges[open_ranges["active_days"] - 1 < recent_days]
    return {
        "wl_near_high": set(expected.loc[expected["from_high"] >= -closeness, "code"]),
        "wl_near_low": set(expected.loc[expected["from_low"] <= closeness, "code"]),
        "wl_alerts": set(expected.loc[expected["days_ago"] < alert_days, "code"]),
        "intact": set(zip(ranges["asx_code"], ranges["horizon"])),
    }


def _assert_tables(at, want):
    assert not at.exception, [e.value for e in at.exception]
    for key in ("wl_near_high", "wl_near_low", "wl_alerts"):
        assert _codes(at, key) == want[key], key
    assert _intact(at) == want["intact"]


def test_defaults_match_independent_recalculation(app, expected, open_ranges):
    tab = app.tabs[1]
    assert [s.value for s in tab.subheader][0] == f"Prices as of {expected['date'].max()}"
    want = _expected_sets(expected, open_ranges)
    _assert_tables(app, want)
    assert all(want[k] for k in want), "every section should have rows on the current data"


PANELS = {"Near 52-week high": "wl_near_high", "Near 52-week low": "wl_near_low",
          "Trend Alerts": "wl_alerts", "Current Detected Ranges": "wl_intact"}


def test_sections_sit_in_collapsible_panels(app):
    panels = {e.label: e for e in app.tabs[1].expander}
    assert list(panels) == ["52 wk AVG", "Near 52-week high", "Near 52-week low", "Trend Alerts", "Current Detected Ranges"]
    assert all(p.proto.expanded for p in panels.values())   # open by default
    outer = panels["52 wk AVG"]
    # High and low are stacked panels of their own inside 52 wk AVG, not side-by-side columns
    assert [e.label for e in outer.expander] == ["Near 52-week high", "Near 52-week low"]
    assert not any(c.expander for c in outer.columns)
    for label, key in PANELS.items():
        assert [d.key for d in panels[label].dataframe] == [key], label
    assert [s.key for s in outer.slider] == ["wl_closeness"]
    assert [s.key for s in panels["Trend Alerts"].slider] == ["wl_alert_days"]
    ranges_panel = panels["Current Detected Ranges"]
    assert [t.key for t in ranges_panel.toggle] == ["wl_recent"]
    assert [n.key for n in ranges_panel.number_input] == ["wl_recent_days"]


def test_controls_change_the_rows(app, expected, open_ranges):
    default = _expected_sets(expected, open_ranges)
    app.slider(key="wl_closeness").set_value(5.0).run()
    wider = _expected_sets(expected, open_ranges, closeness=0.05)
    _assert_tables(app, wider)
    assert wider["wl_near_high"] > default["wl_near_high"]

    app.slider(key="wl_closeness").set_value(2.0).run()
    for days in (1, 20):
        app.slider(key="wl_alert_days").set_value(days).run()
        _assert_tables(app, _expected_sets(expected, open_ranges, alert_days=days))
    assert _codes(app, "wl_alerts") != default["wl_alerts"]

    app.slider(key="wl_alert_days").set_value(5).run()
    app.toggle(key="wl_recent").set_value(True).run()
    for days in (10, 100):
        app.number_input(key="wl_recent_days").set_value(days).run()
        _assert_tables(app, _expected_sets(expected, open_ranges, recent_days=days))
    app.number_input(key="wl_recent_days").set_value(10).run()
    assert _intact(app) != default["intact"]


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
