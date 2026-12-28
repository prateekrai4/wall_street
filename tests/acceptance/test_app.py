"""C-010: the Streamlit app against the generated results."""

import base64
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from rangescan import data, pipeline
from rangescan.indicators import sma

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


def _values(field) -> np.ndarray:
    """Plotly serialises numeric arrays either as lists or as base64 typed arrays."""
    if isinstance(field, dict) and "bdata" in field:
        return np.frombuffer(base64.b64decode(field["bdata"]), dtype=np.dtype(field["dtype"]))
    return np.asarray([np.nan if v is None else v for v in field], dtype=float)


def _traces(at, name=None, kind=None):
    return [t for t in _chart_spec(at)["data"]
            if (name is None or t.get("name") == name) and (kind is None or t.get("type") == kind)]


RANGE_TRACES = ("Support", "Resistance", "Support touch", "Resistance touch")


def test_three_tabs_with_placeholders(app):
    assert [t.label for t in app.tabs] == ["Research screener", "Live watchlist", "Strategy backtest"]
    assert app.tabs[1].subheader[0].value.startswith("Prices as of")
    assert {"wl_near_high", "wl_near_low", "wl_alerts", "wl_intact"} <= {d.key for d in app.tabs[1].dataframe}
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


def test_chart_views_regroup_candles_but_keep_daily_ranges(app):
    counts, range_traces = {}, {}
    for view in ("Daily", "Weekly", "Monthly", "Yearly"):
        app.radio(key="chart_view").set_value(view).run()
        assert not app.exception
        [candle] = _traces(app, kind="candlestick")
        counts[view] = len(candle["x"])
        range_traces[view] = [t for t in _traces(app) if t.get("name") in RANGE_TRACES]
    assert counts["Daily"] > counts["Weekly"] > counts["Monthly"] > counts["Yearly"] >= 1
    assert range_traces["Daily"], "selected stock should have range traces"
    for view in ("Weekly", "Monthly", "Yearly"):
        assert range_traces[view] == range_traces["Daily"], view


def test_chart_styles_in_every_view(app):
    code = _table(app)["Code"].iloc[0]
    cleaned, _, _ = pipeline.load_clean(data.DEFAULT_PRICES_DIR, code)
    baseline = None
    for view in ("Daily", "Weekly", "Monthly", "Yearly"):
        app.radio(key="chart_view").set_value(view).run()
        for style in ("Candles", "Line", "Both"):
            app.radio(key="chart_style").set_value(style).run()
            assert not app.exception
            candle, line = _traces(app, kind="candlestick"), _traces(app, name="Close")
            assert bool(candle) == (style in ("Candles", "Both")), (view, style)
            assert bool(line) == (style in ("Line", "Both")), (view, style)
            if line:
                # The line follows each period's last close
                closes = cleaned.set_index("date")["close"]
                expected = closes if view == "Daily" else closes.resample(
                    {"Weekly": "W-FRI", "Monthly": "ME", "Yearly": "YE"}[view]).last().dropna()
                np.testing.assert_allclose(_values(line[0]["y"]), expected.to_numpy(), rtol=1e-9)
            ranges_drawn = [t for t in _traces(app) if t.get("name") in RANGE_TRACES]
            baseline = ranges_drawn if baseline is None else baseline
            assert ranges_drawn == baseline, (view, style)


def test_moving_average_toggles_match_trend_label_averages(app):
    code = _table(app)["Code"].iloc[0]
    cleaned, _, _ = pipeline.load_clean(data.DEFAULT_PRICES_DIR, code)
    close = cleaned["close"].to_numpy(dtype=float)
    assert not [t for t in _traces(app) if t.get("name", "").endswith("-day average")]  # off by default
    key_colours = {}
    for md in app.markdown:
        found = re.search(r'color:(#[0-9a-fA-F]{6}).*data-ma="(\d+)"', md.value)
        if found:
            key_colours[int(found.group(2))] = found.group(1).lower()
    assert set(key_colours) == {20, 50, 200}
    for view in ("Daily", "Weekly"):
        app.radio(key="chart_view").set_value(view).run()
        for window in (20, 50, 200):
            app.checkbox(key=f"ma{window}").check().run()
            assert not app.exception
            [line] = _traces(app, name=f"{window}-day average")
            np.testing.assert_allclose(_values(line["y"]), sma(close, window), rtol=1e-9, equal_nan=True)
            assert line["line"]["color"].lower() == key_colours[window]
            assert line.get("showlegend", True) is not False
        for window in (20, 50, 200):
            app.checkbox(key=f"ma{window}").uncheck().run()


RULES = {"Weekly": "W-FRI", "Monthly": "ME", "Yearly": "YE"}


def _displayed(cleaned, view):
    """Independent regrouping of the daily bars for a view."""
    daily = cleaned.set_index("date")
    if view == "Daily":
        return daily[["open", "close", "volume"]]
    g = daily.resample(RULES[view])
    out = pd.DataFrame({"open": g["open"].first(), "close": g["close"].last(),
                        "volume": g["volume"].sum(), "days": g["close"].count()})
    return out[out["days"] > 0]


def _wilder_rsi(close, n=14):
    close = list(close)
    out = [np.nan] * len(close)
    if len(close) <= n:
        return np.array(out)
    gains = [max(b - a, 0.0) for a, b in zip(close, close[1:])]
    losses = [max(a - b, 0.0) for a, b in zip(close, close[1:])]
    g, l = sum(gains[:n]) / n, sum(losses[:n]) / n
    out[n] = 100.0 if l == 0 else 100 - 100 / (1 + g / l)
    for i in range(n + 1, len(close)):
        g = (g * (n - 1) + gains[i - 1]) / n
        l = (l * (n - 1) + losses[i - 1]) / n
        out[i] = 100.0 if l == 0 else 100 - 100 / (1 + g / l)
    return np.array(out)


def test_volume_panel(app):
    code = _table(app)["Code"].iloc[0]
    cleaned, _, _ = pipeline.load_clean(data.DEFAULT_PRICES_DIR, code)
    for view in ("Daily", "Weekly"):
        app.radio(key="chart_view").set_value(view).run()
        shown = _displayed(cleaned, view)
        [bars] = _traces(app, name="Volume", kind="bar")
        np.testing.assert_allclose(_values(bars["y"]), shown["volume"].to_numpy(dtype=float))
        previous = shown["close"].shift(1).fillna(shown["open"])
        up = (shown["close"] >= previous).to_numpy()
        colours = bars["marker"]["color"]
        assert len(colours) == len(up) and len(set(colours)) == 2
        assert all((c == colours[int(np.argmax(up))]) == u for c, u in zip(colours, up))
        assert not _traces(app, name="20-period average volume")
        app.checkbox(key="vol_avg").check().run()
        [avg] = _traces(app, name="20-period average volume")
        np.testing.assert_allclose(_values(avg["y"]), shown["volume"].rolling(20).mean().to_numpy(),
                                   rtol=1e-9, equal_nan=True)
        app.checkbox(key="vol_avg").uncheck().run()


def test_rsi_panel(app):
    code = _table(app)["Code"].iloc[0]
    cleaned, _, _ = pipeline.load_clean(data.DEFAULT_PRICES_DIR, code)
    for view in ("Daily", "Weekly"):
        app.radio(key="chart_view").set_value(view).run()
        shown = _displayed(cleaned, view)
        [line] = _traces(app, name="RSI (14)")
        values = _values(line["y"])
        np.testing.assert_allclose(values, _wilder_rsi(shown["close"]), rtol=1e-9, equal_nan=True)
        finite = values[np.isfinite(values)]
        assert len(finite) and finite.min() >= 0 and finite.max() <= 100
        assert list(_values(_traces(app, name="RSI 70 (overbought)")[0]["y"])) == [70, 70]
        assert list(_values(_traces(app, name="RSI 30 (oversold)")[0]["y"])) == [30, 30]


def test_breakout_markers_only_for_broken_ranges(app):
    app.checkbox(key="show_all").check().run()
    ranges = pd.read_csv(pipeline.DEFAULT_OUT / "ranges.csv", dtype={"asx_code": str}, keep_default_na=False)
    short = ranges[ranges["horizon"] == "short"]
    open_only = sorted(set(short["asx_code"]) - set(short.loc[short["status"] != "open", "asx_code"]))
    candidates = [c for c in open_only if c in set(_table(app)["Code"])][:1] + list(_table(app)["Code"].iloc[:2])
    for code in candidates:
        app.selectbox(key="stock").set_value(code).run()
        assert not app.exception
        broken = int((short[short["asx_code"] == code]["breakout_direction"] != "").sum())
        markers = _traces(app, name="Breakout")
        if broken == 0:
            assert not markers, f"{code} has only open ranges but shows a Breakout marker"
        else:
            [m] = markers
            assert len(m["x"]) == broken and None not in m["x"], code


def test_grouped_candles_are_centred_on_their_period(app):
    for view, period in (("Monthly", "M"), ("Yearly", "Y")):
        app.radio(key="chart_view").set_value(view).run()
        [candle] = _traces(app, kind="candlestick")
        xs = pd.to_datetime(candle["x"])
        periods = xs.to_period(period)
        mids = periods.start_time + (periods.end_time - periods.start_time) / 2
        assert (abs(xs - mids) < pd.Timedelta(days=1)).all(), view
        touches = pd.to_datetime([d for t in _traces(app, name="Support touch") for d in t["x"]])
        for d in touches:
            nearest = xs[np.argmin(abs(xs - d))]
            assert nearest.to_period(period) == d.to_period(period), (view, d)


def test_empty_filter_keeps_settings_panel(app):
    # Long ranges need 250+ trading days of touches, so none can be confirmed
    # before the 200-day average exists: long + unlabelled is always empty.
    app.selectbox(key="horizon").set_value("long").run()
    app.selectbox(key="trend").set_value("unlabelled").run()
    assert not app.exception
    assert any("No stocks match" in i.value for i in app.info)
    labels = [e.label for e in app.expander]
    assert "Detection settings and re-run" in labels
    assert "Skipped stocks and data coverage" in labels
