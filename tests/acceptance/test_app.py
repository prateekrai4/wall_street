"""C-010: the Streamlit app against the generated results."""

import base64
import functools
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
    assert any("Strategy" in d.value.columns for d in app.tabs[2].dataframe if d.key is None)   # comparison table
    assert [r.key for r in app.tabs[2].radio][0] == "bt_strategy"


def _priced_codes() -> list[str]:
    return [c for c in data.load_universe()["asx_code"] if data.price_path(data.DEFAULT_PRICES_DIR, c).exists()]


def test_screener_table_lists_every_stock_with_prices_ranked_first(app):
    table = _table(app)
    assert sorted(table["Code"]) == sorted(_priced_codes())
    for col in ("Reliability score", "Hold rate", "Tests", "Ranges", "Time in range", "Latest support",
                "Latest resistance", "52-week high", "52-week low"):
        assert col in table.columns, col
    ranks = table["Rank"].dropna().astype(int).tolist()
    summary = json.loads((pipeline.DEFAULT_OUT / "run_summary.json").read_text())
    assert ranks == list(range(1, summary["processed"] + 1))
    ranked = table["Rank"].notna().tolist()
    assert ranked == sorted(ranked, reverse=True), "stocks without a rank must come after every ranked stock"


def test_screener_table_52_week_columns_match_the_price_files(app):
    table = _table(app).set_index("Code")
    codes = list(table.index[:8]) + list(_skipped())   # ranked stocks, then stocks that were not analysed
    for code in (c for c in codes if c in table.index):
        bars, _, _ = pipeline.load_clean(data.DEFAULT_PRICES_DIR, code, min_days=1)
        window = bars.iloc[-250:]
        assert table.loc[code, "52-week high"] == pytest.approx(window["high"].max()), code
        assert table.loc[code, "52-week low"] == pytest.approx(window["low"].min()), code


def _independent_changes(close: pd.Series) -> dict:
    """Own least-squares and moving-average code, written without rangescan.indicators."""
    def change(n):
        if len(close) < n:
            return np.nan
        y = close.to_numpy()[-n:]
        x = np.arange(n) - (n - 1) / 2
        slope = (x * (y - y.mean())).sum() / (x ** 2).sum()
        return slope * (n - 1) / y.mean()

    m20, m50, m200 = (close.rolling(w).mean().iloc[-1] for w in (20, 50, 200))
    if np.isnan(m200):
        current = "unlabelled"
    else:
        current = "uptrend" if m20 > m50 > m200 else "downtrend" if m20 < m50 < m200 else "sideways"
    return {"6 months": change(126), "12 months": change(250), "Current Trend": current}


@functools.lru_cache(maxsize=1)
def _expected_trends() -> pd.DataFrame:
    """The three trend columns for every stock with prices: best-fit changes, then percentile grades."""
    rows = {}
    for code in _priced_codes():
        bars, _, _ = pipeline.load_clean(data.DEFAULT_PRICES_DIR, code, min_days=1)
        rows[code] = _independent_changes(bars["close"])
    frame = pd.DataFrame.from_dict(rows, orient="index")
    for window in ("6 months", "12 months"):
        changes = frame[window].dropna()
        cuts = {
            "up": np.percentile(changes[changes >= 0.05], [100 / 3, 200 / 3]),
            "down": np.percentile(-changes[changes <= -0.05], [100 / 3, 200 / 3]),
        }

        def grade(c):
            if np.isnan(c):
                return "unlabelled"
            if abs(c) < 0.05:
                return "sideways"
            side = "up" if c > 0 else "down"
            tier = int((abs(c) >= cuts[side] - 1e-9).sum())   # a change on a cut takes the higher tier
            return f"{('slight', 'moderate', 'high')[tier]} {side}trend"

        frame[f"{window} Trend"] = frame[window].map(grade)
    return frame[["6 months Trend", "12 months Trend", "Current Trend"]]


def test_screener_trend_columns_match_an_independent_recalculation(app):
    table = _table(app).set_index("Code")
    assert list(table.columns)[-5:] == ["52-week high", "52-week low", "6 months Trend", "12 months Trend",
                                        "Current Trend"]
    want = _expected_trends()
    assert sorted(table.index) == sorted(want.index)
    for column in want.columns:
        got = table.loc[want.index, column]
        assert (got == want[column]).all(), [(c, got[c], want.loc[c, column]) for c in want.index[got != want[column]]]
    # Stocks with less than a full window of history are unlabelled, not guessed
    for code in (c for c, why in _skipped().items() if why.startswith("short history")):
        assert table.loc[code, "12 months Trend"] == "unlabelled", code


def test_6_and_12_month_trends_are_graded_slight_moderate_high_by_percentile(app):
    table = _table(app)
    allowed = {"sideways", "unlabelled"} | {f"{t} {s}trend" for t in ("slight", "moderate", "high")
                                           for s in ("up", "down")}
    for column in ("6 months Trend", "12 months Trend"):
        counts = table[column].value_counts()
        assert set(counts.index) <= allowed, column
        for side in ("uptrend", "downtrend"):
            tiers = [counts.get(f"{t} {side}", 0) for t in ("slight", "moderate", "high")]
            assert min(tiers) > 0 and max(tiers) - min(tiers) <= 2, (column, side, tiers)   # three near-equal groups
    # Current Trend keeps the plain 20/50/200-day labels
    assert set(table["Current Trend"]) <= {"uptrend", "downtrend", "sideways", "unlabelled"}


def _fit_traces(at) -> list:
    return [t for t in _chart_spec(at)["data"] if "best fit" in str(t.get("name"))]


def test_best_fit_lines_toggle_on_the_screener_chart(app):
    assert not _fit_traces(app)
    code = app.selectbox(key="stock").value
    bars, _, _ = pipeline.load_clean(data.DEFAULT_PRICES_DIR, code, min_days=1)
    want = _expected_trends().loc[code]
    for key, label, n in (("fit6", "6 months", 126), ("fit12", "12 months", 250)):
        app.checkbox(key=key).set_value(True).run()
        assert not app.exception, [e.value for e in app.exception]
        [line] = _fit_traces(app)
        assert line["name"].startswith(f"{label} best fit: {want[label + ' Trend']} ("), line["name"]
        slope, start = np.polyfit(np.arange(n), bars["close"].to_numpy()[-n:], 1)
        assert line["y"] == pytest.approx([start, start + slope * (n - 1)])
        first, last = (pd.Timestamp(x) for x in line["x"])
        assert (first, last) == (bars["date"].iloc[-n], bars["date"].iloc[-1])
        app.checkbox(key=key).set_value(False).run()
        assert not _fit_traces(app), key
    app.checkbox(key="fit6").set_value(True).run()
    app.checkbox(key="fit12").set_value(True).run()
    assert len(_fit_traces(app)) == 2


def test_best_fit_line_needs_a_full_window_of_history(app):
    short_history = next(c for c, why in _skipped().items() if why.startswith("short history"))
    app.selectbox(key="stock").set_value(short_history).run()
    app.checkbox(key="fit6").set_value(True).run()
    app.checkbox(key="fit12").set_value(True).run()
    assert not app.exception, [e.value for e in app.exception]
    assert not _fit_traces(app)
    assert any("Not enough history" in c.value for c in app.caption)


def test_horizon_changes_the_ranking_but_not_the_stocks(app):
    short_all = _table(app)
    app.selectbox(key="horizon").set_value("long").run()
    long_all = _table(app)
    assert not app.exception
    assert sorted(long_all["Code"]) == sorted(short_all["Code"])
    assert list(long_all["Code"]) != list(short_all["Code"])


def test_trend_filter_and_insufficient_evidence_toggle_are_gone(app):
    assert [s.key for s in app.tabs[0].selectbox] == ["horizon", "stock"]
    assert "show_all" not in {c.key for c in app.tabs[0].checkbox}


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


def test_chart_draws_ranges_from_both_horizons_whichever_the_table_shows(app):
    ranges = pd.read_csv(pipeline.DEFAULT_OUT / "ranges.csv", dtype={"asx_code": str}, keep_default_na=False)
    horizons = ranges.groupby("asx_code")["horizon"].agg(set)
    long_only = sorted(c for c, h in horizons.items() if h == {"long"})
    both = sorted(c for c, h in horizons.items() if h == {"short", "long"})
    assert long_only and both, "expected stocks with long-only ranges and with ranges on both horizons"
    for code in (long_only[0], both[0]):
        mine = ranges[ranges["asx_code"] == code]
        for horizon in ("short", "long"):
            app.selectbox(key="horizon").set_value(horizon).run()
            app.selectbox(key="stock").set_value(code).run()
            assert not app.exception, [e.value for e in app.exception]
            support = [t for t in _chart_spec(app)["data"] if t.get("name") == "Support"]
            resistance = [t for t in _chart_spec(app)["data"] if t.get("name") == "Resistance"]
            assert len(support) == len(resistance) == len(mine), (code, horizon)
            assert sorted(t["y"][0] for t in support) == pytest.approx(sorted(mine["support"])), (code, horizon)
            assert sorted(t["y"][0] for t in resistance) == pytest.approx(sorted(mine["resistance"])), (code, horizon)
            range_table = app.dataframe[1].value
            assert list(range_table.columns)[0] == "horizon", (code, horizon)
            assert sorted(range_table["horizon"]) == sorted(mine["horizon"]), (code, horizon)


def test_breakout_markers_only_for_broken_ranges(app):
    ranges = pd.read_csv(pipeline.DEFAULT_OUT / "ranges.csv", dtype={"asx_code": str}, keep_default_na=False)
    # The chart draws ranges from both horizons, so every range counts
    open_only = sorted(set(ranges["asx_code"]) - set(ranges.loc[ranges["status"] != "open", "asx_code"]))
    candidates = [c for c in open_only if c in set(_table(app)["Code"])][:1] + list(_table(app)["Code"].iloc[:2])
    for code in candidates:
        app.selectbox(key="stock").set_value(code).run()
        assert not app.exception
        broken = int((ranges[ranges["asx_code"] == code]["breakout_direction"] != "").sum())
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


def test_settings_panel_and_skipped_list_on_both_horizons(app):
    for horizon in ("short", "long"):
        app.selectbox(key="horizon").set_value(horizon).run()
        assert not app.exception
        labels = [e.label for e in app.expander]
        assert "Detection settings and re-run" in labels, horizon
        assert "Skipped stocks and data coverage" in labels, horizon


def _picker_codes(at) -> list[str]:
    return [o.split(" - ")[0] for o in at.selectbox(key="stock").options]


def _skipped() -> dict:
    summary = json.loads((pipeline.DEFAULT_OUT / "run_summary.json").read_text())
    return {s["asx_code"]: s["reason"] for s in summary["skipped_stocks"]}


def test_picker_lists_every_stock_with_prices_and_starts_on_the_top_row(app):
    want = _priced_codes()
    assert _picker_codes(app) == want
    assert len(want) == len(_table(app))
    assert app.selectbox(key="stock").value == _table(app)["Code"].iloc[0]
    assert not {c for c, why in _skipped().items() if why == "no price file"} & set(want)


def test_any_listed_stock_can_be_charted_with_a_note_when_it_has_no_score(app):
    skipped = _skipped()
    table = _table(app)
    unscored = table.loc[table["Reliability score"].isna() & ~table["Code"].isin(skipped), "Code"].iloc[0]
    short_history = [c for c, why in skipped.items() if why.startswith("short history")]
    assert short_history, "expected some stocks with too little history to analyse"
    for code, note in ((unscored, "fewer than 2 tests"), *((c, "was not analysed") for c in short_history)):
        app.selectbox(key="stock").set_value(code).run()
        assert not app.exception, (code, [e.value for e in app.exception])
        assert app.get("plotly_chart"), code
        assert any(c.value.startswith(code) and note in c.value for c in app.caption), code


def test_chosen_stock_stays_when_the_horizon_changes(app):
    code = _table(app)["Code"].iloc[5]
    app.selectbox(key="stock").set_value(code).run()
    app.selectbox(key="horizon").set_value("long").run()
    assert not app.exception, [e.value for e in app.exception]
    assert app.selectbox(key="stock").value == code
    assert app.get("plotly_chart")


def test_52_week_levels_toggle_on_the_screener_chart(app):
    assert not _traces(app, name="52-week high") and not _traces(app, name="52-week low")
    app.checkbox(key="wk52").set_value(True).run()
    assert not app.exception, [e.value for e in app.exception]
    bars, _, _ = pipeline.load_clean(data.DEFAULT_PRICES_DIR, app.selectbox(key="stock").value)
    window = bars.iloc[-250:]
    [high] = _traces(app, name="52-week high")
    [low] = _traces(app, name="52-week low")
    assert high["y"] == pytest.approx([window["high"].max()] * 2)
    assert low["y"] == pytest.approx([window["low"].min()] * 2)
    app.checkbox(key="wk52").set_value(False).run()
    assert not _traces(app, name="52-week high")


def test_min_span_days_is_configurable_and_named_in_the_horizon_label(app):
    box = app.number_input(key="opt_min_span_days")
    assert (box.value, box.min, box.max) == (20, 20, 120)
    used = json.loads((pipeline.DEFAULT_OUT / "run_summary.json").read_text())["settings"]["min_span_days"]
    assert app.selectbox(key="horizon").options[0] == f"Short ({used}-120 trading days)"
