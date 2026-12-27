"""C-010: the Streamlit app against the generated results."""

import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[2] / "app" / "streamlit_app.py")


@pytest.fixture()
def app():
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def _table(at):
    return at.dataframe[0].value


def _chart_spec(at) -> dict:
    charts = at.get("plotly_chart")
    assert charts, "no chart rendered"
    return json.loads(charts[0].proto.spec)


def test_three_tabs_with_placeholders(app):
    assert [t.label for t in app.tabs] == ["Research screener", "Live watchlist", "Strategy backtest"]
    assert "coming in the next slice" in app.tabs[1].info[0].value
    assert "coming in a later slice" in app.tabs[2].info[0].value


def test_screener_table_ranked_and_non_empty(app):
    table = _table(app)
    assert len(table) > 0
    assert list(table["Rank"]) == sorted(table["Rank"])
    for col in ("Reliability score", "Hold rate", "Tests", "Ranges", "Time in range", "Latest support", "Latest resistance"):
        assert col in table.columns, col


def test_filters_change_the_rows(app):
    short_all = _table(app)
    app.selectbox(key="horizon").set_value("long").run()
    long_all = _table(app)
    app.selectbox(key="horizon").set_value("short").run()
    app.selectbox(key="trend").set_value("uptrend").run()
    short_up = _table(app)
    assert not app.exception
    assert len(long_all) != len(short_all) or list(long_all["Code"]) != list(short_all["Code"])
    assert len(short_up) != len(short_all) or list(short_up["Code"]) != list(short_all["Code"])


def test_chart_shows_levels_and_touches_for_selected_stock(app):
    names = {trace.get("name") for trace in _chart_spec(app)["data"]}
    assert {"Support", "Resistance", "Support touch", "Resistance touch", "Confirmation date"} <= names
    second = _table(app)["Code"].iloc[1]
    app.selectbox(key="stock").set_value(second).run()
    assert not app.exception
    names = {trace.get("name") for trace in _chart_spec(app)["data"]}
    assert {"Support", "Resistance", "Support touch", "Resistance touch"} <= names
