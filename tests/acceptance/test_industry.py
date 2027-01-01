"""The industry picker above the tabs: it narrows all three tabs to one GICS industry group."""

from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from rangescan import data

APP = str(Path(__file__).resolve().parents[2] / "app" / "streamlit_app.py")
UNIVERSE = data.load_universe()
INDUSTRY = dict(zip(UNIVERSE["asx_code"], UNIVERSE["industry"]))
INDUSTRIES = sorted(set(INDUSTRY.values()))


@pytest.fixture()
def app():
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    _ok(at)
    return at


def _ok(at):
    assert not at.exception, [e.value for e in at.exception]


def _choose(at, industry):
    at.selectbox(key="industry").set_value(industry).run()
    _ok(at)


def _codes_shown(tab) -> set[str]:
    return {c for d in tab.dataframe if "Code" in d.value.columns for c in d.value["Code"]}


def _comparison(at) -> pd.DataFrame:
    return next(d.value for d in at.tabs[2].dataframe if "Strategy" in d.value.columns)


def test_every_stock_has_an_industry():
    assert all(INDUSTRY.values())
    assert len(INDUSTRIES) == 24


@pytest.mark.parametrize("part", range(3))
def test_each_industry_shows_only_its_stocks_in_every_tab(app, part):
    everything = app.dataframe[0].value
    assert app.selectbox(key="industry").options == ["All industries", *INDUSTRIES]
    for industry in INDUSTRIES[part::3]:
        _choose(app, industry)
        table = app.dataframe[0].value
        # The same rows, in the same order and with the same ranks and grades, as in the full table
        expected = everything[everything["Code"].map(INDUSTRY) == industry]
        pd.testing.assert_frame_equal(table.reset_index(drop=True), expected.reset_index(drop=True),
                                      check_dtype=False)   # an all-blank column loses its text type
        assert INDUSTRY[app.selectbox(key="stock").value] == industry
        for tab in app.tabs:
            assert {INDUSTRY[c] for c in _codes_shown(tab)} <= {industry}, (industry, tab.label)
    _choose(app, "All industries")
    pd.testing.assert_frame_equal(app.dataframe[0].value, everything)


def test_the_chosen_stock_stays_when_it_is_in_the_industry(app):
    second = next(c for c in app.dataframe[0].value["Code"][1:] if INDUSTRY[c] == "Materials")
    app.selectbox(key="stock").set_value(second).run()
    _choose(app, "Materials")
    assert app.selectbox(key="stock").value == second
    _choose(app, "Banks")
    assert app.selectbox(key="stock").value == app.dataframe[0].value["Code"].iloc[0]


def test_watchlist_chart_hides_for_a_stock_outside_the_industry(app):
    app.session_state["wl_stock"] = "BHP"
    _choose(app, "Materials")
    assert any(s.value.startswith("BHP - ") for s in app.tabs[1].subheader)
    _choose(app, "Banks")
    assert not any(s.value.startswith("BHP - ") for s in app.tabs[1].subheader)


def test_backtest_industries_add_up_and_switched_off_stocks_are_remembered(app):
    whole = _comparison(app).set_index("Strategy")
    toggles = [t.key for t in app.tabs[2].toggle if t.key.startswith("bt_trend_on_")]
    off = next(k for k in toggles if INDUSTRY[k.removeprefix("bt_trend_on_")] == "Materials")
    app.toggle(key=off).set_value(False).run()
    _ok(app)
    switched = _comparison(app).set_index("Strategy")
    assert switched.loc["Trend (20/50/200)", "Trades"] < whole.loc["Trend (20/50/200)", "Trades"]
    trades, net = 0, 0.0
    for industry in INDUSTRIES:
        _choose(app, industry)
        rows = _comparison(app).set_index("Strategy")
        trades, net = trades + rows["Trades"], net + rows["Net profit ($)"]
    _choose(app, "All industries")
    assert app.toggle(key=off).value is False
    back = _comparison(app).set_index("Strategy")
    pd.testing.assert_frame_equal(back, switched)
    pd.testing.assert_series_equal(trades, back["Trades"])
    pd.testing.assert_series_equal(net, back["Net profit ($)"])
