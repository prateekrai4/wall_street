"""ASX 300 range scanner: Research screener, Live watchlist, Strategy backtest.

Run from the project folder:  streamlit run app/streamlit_app.py
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rangescan import data, pipeline, watchlist  # noqa: E402
from rangescan.indicators import rsi, sma  # noqa: E402
from rangescan.ranking import TREND_FILTERS  # noqa: E402
from rangescan.settings import (  # noqa: E402
    NAMED_OPTIONS, STRICT_MIN_SPAN_DAYS, STRICT_MIN_TOUCHES, from_options, load_defaults,
)

RESULTS_DIR = Path(os.environ.get("RANGESCAN_RESULTS_DIR", pipeline.DEFAULT_OUT))
PRICES_DIR = Path(os.environ.get("RANGESCAN_PRICES_DIR", data.DEFAULT_PRICES_DIR))

HORIZON_LABELS = {"short": "Short (40-120 trading days)", "long": "Long (250+ trading days)"}
# Candle views regroup the daily bars for display only; detection always uses daily bars.
CHART_VIEWS = {"Daily": None, "Weekly": "W-FRI", "Monthly": "ME", "Yearly": "YE"}
CHART_STYLES = ("Candles", "Line", "Both")
CLOSE_LINE_COLOR = "#37474f"
UP_COLOR, DOWN_COLOR = "#26a69a", "#ef5350"
VOLUME_AVERAGE = 20
RSI_PERIOD = 14
MOVING_AVERAGES = {20: "#6a1b9a", 50: "#ef6c00", 200: "#00838f"}
OPTION_HELP = {
    "swing_strength": "Bars on each side that make a swing high or low",
    "tolerance_atr": "Touch and breakout tolerance, as a multiple of 14-day ATR",
    "min_inside_share": "Share of closes that must stay inside the band",
    "breakout_closes": "Consecutive closes beyond a level that count as a breakout",
    "reset_atr": "Move away from a level (in ATR) before another touch or test counts",
    "min_width_atr": "Minimum range width, as a multiple of 14-day ATR",
}
TABLE_COLUMNS = {
    "rank": "Rank", "asx_code": "Code", "company_name": "Company", "score": "Reliability score",
    "hold_rate": "Hold rate", "holds": "Holds", "tests": "Tests", "ranges": "Ranges",
    "time_in_range": "Time in range", "open_ranges": "Open now", "latest_support": "Latest support",
    "latest_resistance": "Latest resistance", "latest_status": "Latest status",
}
RANGE_TABLE_COLUMNS = [
    "range_no", "support", "resistance", "width_pct", "first_touch_date", "confirmation_date",
    "trend_at_confirmation", "share_uptrend", "share_downtrend", "share_sideways",
    "tests", "holds", "hold_rate", "status", "end_date", "excused_exdiv_dates",
]
# Watchlist defaults: closeness to the 52-week high or low (%), trend-alert window and
# the 'Recently confirmed only' window (trading days)
WATCHLIST_CLOSENESS = 2.0
WATCHLIST_ALERT_DAYS = 5
WATCHLIST_RECENT_DAYS = 60
NEAR_HIGH_COLUMNS = {
    "asx_code": "Code", "company_name": "Company", "in_index": "In index now", "last_close": "Last close",
    "high_52w": "52-week high", "pct_from_high": "From high", "trend": "Trend",
}
NEAR_LOW_COLUMNS = {
    "asx_code": "Code", "company_name": "Company", "in_index": "In index now", "last_close": "Last close",
    "low_52w": "52-week low", "pct_from_low": "From low", "trend": "Trend",
}
ALERT_COLUMNS = {
    "asx_code": "Code", "company_name": "Company", "new_trend": "New trend", "entry_date": "Entered",
    "days_ago": "Trading days ago", "previous_trend": "Previous trend", "trend": "Trend now",
    "last_close": "Last close",
}
INTACT_COLUMNS = {
    "asx_code": "Code", "company_name": "Company", "horizon": "Horizon", "support": "Support",
    "resistance": "Resistance", "confirmation_date": "Confirmed", "days_since": "Trading days since",
    "position": "Position in range", "stock_score": "Reliability score", "stock_hold_rate": "Hold rate",
    "stock_tests": "Tests", "stock_ranges": "Ranges",
}


def _stamp(path: Path) -> float:
    return path.stat().st_mtime if path.exists() else 0.0


@st.cache_data(show_spinner=False)
def load_results(results_dir: str, stamp: float):
    base = Path(results_dir)
    read = lambda name: pd.read_csv(base / name, dtype={"asx_code": str}, keep_default_na=False, na_values=[""])
    summary = json.loads((base / "run_summary.json").read_text())
    return read("ranges.csv"), read("scores.csv"), summary


@st.cache_data(show_spinner=False)
def load_names() -> dict:
    universe = data.load_universe()
    return dict(zip(universe["asx_code"], universe["company_name"]))


@st.cache_data(show_spinner=False)
def load_in_index() -> dict:
    universe = data.load_universe()
    return dict(zip(universe["asx_code"], universe["in_current_index"]))


@st.cache_data(show_spinner=False)
def load_bars(code: str) -> pd.DataFrame | None:
    cleaned, _, _ = pipeline.load_clean(PRICES_DIR, code)
    return cleaned


def _prices_stamp() -> float:
    return max((p.stat().st_mtime for p in PRICES_DIR.glob("*.csv")), default=0.0)


@st.cache_data(show_spinner=False)
def load_watchlist(prices_dir: str, stamp: float) -> pd.DataFrame:
    return watchlist.build(data.load_universe()["asx_code"], prices_dir)


def screener_table(ranges: pd.DataFrame, scores: pd.DataFrame, horizon: str, trend: str, show_all: bool) -> pd.DataFrame:
    table = scores[(scores["horizon"] == horizon) & (scores["trend_filter"] == trend)].copy()
    if not show_all:
        table = table[~table["insufficient_evidence"].astype(str).str.lower().eq("true")]
    sel = ranges[ranges["horizon"] == horizon]
    if trend != "all":
        sel = sel[sel["trend_at_confirmation"] == trend]
    latest = sel.sort_values("confirmation_date").groupby("asx_code").tail(1).set_index("asx_code")
    table["latest_support"] = table["asx_code"].map(latest["support"])
    table["latest_resistance"] = table["asx_code"].map(latest["resistance"])
    table["latest_status"] = table["asx_code"].map(latest["status"])
    table["company_name"] = table["asx_code"].map(load_names())
    return table[list(TABLE_COLUMNS)].rename(columns=TABLE_COLUMNS)


def _dates(cell) -> list[pd.Timestamp]:
    if not isinstance(cell, str) or not cell:
        return []
    return [pd.Timestamp(d) for d in cell.split(";")]


def candles(bars: pd.DataFrame, view: str) -> pd.DataFrame:
    """Daily bars regrouped for display.

    Each grouped period is plotted at the middle of its calendar period, so the
    daily-dated range markers fall within their period's candle. Columns:
    date (plot position), start, end, open, high, low, close, volume.
    """
    rule = CHART_VIEWS[view]
    if rule is None:
        out = bars[["date", "open", "high", "low", "close", "volume"]].copy()
        out["start"] = out["end"] = out["date"]
        return out
    grouped = bars.set_index("date").resample(rule)
    out = pd.DataFrame({
        "open": grouped["open"].first(), "high": grouped["high"].max(), "low": grouped["low"].min(),
        "close": grouped["close"].last(), "volume": grouped["volume"].sum(), "days": grouped["close"].count(),
    })
    out = out[out["days"] > 0]
    periods = out.index.to_period({"W-FRI": "W-FRI", "ME": "M", "YE": "Y"}[rule])
    out["start"], out["end"] = periods.start_time, periods.end_time
    out["date"] = out["start"] + (out["end"] - out["start"]) / 2
    return out.drop(columns="days").reset_index(drop=True)


def volume_colours(shown: pd.DataFrame) -> list[str]:
    """Green when the period closed above the previous period's close, red otherwise."""
    previous = shown["close"].shift(1).fillna(shown["open"])
    return [UP_COLOR if c >= p else DOWN_COLOR for c, p in zip(shown["close"], previous)]


def range_chart(code: str, bars: pd.DataFrame, stock_ranges: pd.DataFrame,
                view: str = "Daily", averages: tuple[int, ...] = (), style: str = "Candles",
                volume_average: bool = False) -> go.Figure:
    shown = candles(bars, view)
    fig = make_subplots(rows=3, cols=1, shared_xaxes=True, row_heights=[0.6, 0.2, 0.2], vertical_spacing=0.03)
    if style in ("Candles", "Both"):
        fig.add_trace(go.Candlestick(
            x=shown["date"], open=shown["open"], high=shown["high"], low=shown["low"], close=shown["close"],
            name=code, showlegend=False,
        ), row=1, col=1)
    if style in ("Line", "Both"):
        fig.add_trace(go.Scatter(
            x=shown["date"], y=shown["close"], mode="lines", name="Close",
            line=dict(color=CLOSE_LINE_COLOR, width=1.5),
        ), row=1, col=1)
    for window in averages:
        # Same daily moving averages that define the trend labels, in every view
        fig.add_trace(go.Scatter(
            x=bars["date"], y=sma(bars["close"].to_numpy(dtype=float), window), mode="lines",
            name=f"{window}-day average", line=dict(color=MOVING_AVERAGES[window], width=1.5),
        ))
    by_date = bars.set_index("date")
    marks = {k: ([], []) for k in ("Support touch", "Resistance touch", "Test", "Excused ex-dividend day", "Breakout")}

    for i, r in enumerate(stock_ranges.itertuples()):
        start = pd.Timestamp(r.first_touch_date)
        end = pd.Timestamp(r.end_date) if isinstance(r.end_date, str) and r.end_date else bars["date"].iloc[-1]
        for level, name, color in ((r.support, "Support", "#2e7d32"), (r.resistance, "Resistance", "#c62828")):
            fig.add_trace(go.Scatter(
                x=[start, end], y=[level, level], mode="lines", name=name, legendgroup=name,
                showlegend=i == 0, line=dict(color=color, width=2),
                hovertemplate=f"{name} %{{y:.3f}}<extra>range {r.range_no}</extra>",
            ))
        fig.add_vline(x=pd.Timestamp(r.confirmation_date), line=dict(color="#1565c0", dash="dot", width=1))
        for d in _dates(r.support_touch_dates):
            marks["Support touch"][0].append(d)
            marks["Support touch"][1].append(by_date["low"].get(d, r.support))
        for d in _dates(r.resistance_touch_dates):
            marks["Resistance touch"][0].append(d)
            marks["Resistance touch"][1].append(by_date["high"].get(d, r.resistance))
        for d in _dates(r.support_test_dates):
            marks["Test"][0].append(d)
            marks["Test"][1].append(r.support)
        for d in _dates(r.resistance_test_dates):
            marks["Test"][0].append(d)
            marks["Test"][1].append(r.resistance)
        for d in _dates(r.excused_exdiv_dates):
            marks["Excused ex-dividend day"][0].append(d)
            marks["Excused ex-dividend day"][1].append(by_date["close"].get(d, r.support))
        if isinstance(r.breakout_direction, str) and r.breakout_direction:
            d = pd.Timestamp(r.end_date)
            marks["Breakout"][0].append(d)
            marks["Breakout"][1].append(by_date["close"].get(d, r.support))

    styles = {
        "Support touch": dict(symbol="triangle-up", color="#2e7d32", size=10),
        "Resistance touch": dict(symbol="triangle-down", color="#c62828", size=10),
        "Test": dict(symbol="circle-open", color="#555555", size=8),
        "Excused ex-dividend day": dict(symbol="diamond", color="#f9a825", size=9),
        "Breakout": dict(symbol="x", color="#000000", size=12),
    }
    for name, (xs, ys) in marks.items():
        if xs:
            fig.add_trace(go.Scatter(x=xs, y=ys, mode="markers", name=name, marker=styles[name]))
    fig.add_trace(go.Scatter(
        x=[None], y=[None], mode="lines", name="Confirmation date", line=dict(color="#1565c0", dash="dot"),
    ))

    # Volume panel: each displayed period's summed volume, optional average line
    fig.add_trace(go.Bar(
        x=shown["date"], y=shown["volume"], name="Volume", marker_color=volume_colours(shown),
        showlegend=False,
    ), row=2, col=1)
    if volume_average:
        fig.add_trace(go.Scatter(
            x=shown["date"], y=shown["volume"].rolling(VOLUME_AVERAGE).mean(), mode="lines",
            name=f"{VOLUME_AVERAGE}-period average volume", line=dict(color="#455a64", width=1.5),
        ), row=2, col=1)

    # RSI panel on the displayed period's closes, with 70 / 30 reference lines
    fig.add_trace(go.Scatter(
        x=shown["date"], y=rsi(shown["close"].to_numpy(dtype=float), RSI_PERIOD), mode="lines",
        name=f"RSI ({RSI_PERIOD})", line=dict(color="#5e35b1", width=1.5),
    ), row=3, col=1)
    edges = [shown["date"].iloc[0], shown["date"].iloc[-1]]
    for level, name in ((70, "RSI 70 (overbought)"), (30, "RSI 30 (oversold)")):
        fig.add_trace(go.Scatter(
            x=edges, y=[level, level], mode="lines", name=name, showlegend=False,
            line=dict(color="#9e9e9e", dash="dash", width=1), hoverinfo="skip",
        ), row=3, col=1)

    fig.update_yaxes(title_text="Price", row=1, col=1)
    fig.update_yaxes(title_text="Volume", row=2, col=1)
    fig.update_yaxes(title_text=f"RSI ({RSI_PERIOD})", range=[0, 100], row=3, col=1)
    fig.update_layout(
        height=760, margin=dict(l=10, r=10, t=30, b=10), xaxis_rangeslider_visible=False,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0), bargap=0.1,
    )
    return fig


def settings_panel(summary: dict):
    active = summary.get("settings", {})
    with st.expander("Detection settings and re-run"):
        st.caption(
            f"Fixed Strict rules: at least {STRICT_MIN_TOUCHES} touches per side and at least "
            f"{STRICT_MIN_SPAN_DAYS} trading days. Current results used: "
            + ", ".join(f"{k} = {active.get(k)}" for k in NAMED_OPTIONS)
        )
        defaults = load_defaults()
        values = {}
        cols = st.columns(3)
        for i, name in enumerate(NAMED_OPTIONS):
            default = getattr(defaults, name)
            with cols[i % 3]:
                if isinstance(default, int):
                    values[name] = st.number_input(name, min_value=1, value=int(default), step=1,
                                                   help=OPTION_HELP[name], key=f"opt_{name}")
                else:
                    values[name] = st.number_input(name, min_value=0.01, value=float(default), step=0.05,
                                                   help=OPTION_HELP[name], key=f"opt_{name}")
        if st.button("Re-run analysis with these settings", key="rerun"):
            try:
                settings = from_options(values)
            except ValueError as err:
                st.error(str(err))
                return
            with st.spinner("Analysing the universe (about 30 seconds)..."):
                pipeline.run(settings, out_dir=RESULTS_DIR, prices_dir=PRICES_DIR)
            st.cache_data.clear()
            st.rerun()


def stock_detail(ranges: pd.DataFrame, table: pd.DataFrame, horizon: str, trend: str):
    code = st.selectbox("Stock", table["Code"].tolist(), key="stock",
                        format_func=lambda c: f"{c} - {load_names().get(c, '')}")
    stock_ranges = ranges[(ranges["asx_code"] == code) & (ranges["horizon"] == horizon)]
    if trend != "all":
        stock_ranges = stock_ranges[stock_ranges["trend_at_confirmation"] == trend]
    stock_chart(code, stock_ranges)


def stock_chart(code: str, stock_ranges: pd.DataFrame, prefix: str = "", table_columns=RANGE_TABLE_COLUMNS):
    """Chart controls, chart and range table for one stock.

    `prefix` keeps each tab's widget keys apart; the screener uses none.
    """
    bars = load_bars(code)
    if bars is None:
        st.info("No usable price history for this stock.")
        return
    v1, v2, v3 = st.columns([3, 2, 3])
    view = v1.radio("Chart view", list(CHART_VIEWS), horizontal=True, key=f"{prefix}chart_view",
                    help="Regroups the prices only; ranges are always detected on daily prices.")
    style = v2.radio("Chart style", CHART_STYLES, horizontal=True, key=f"{prefix}chart_style",
                     help="Line follows each period's closing price.")
    toggles = v3.columns(len(MOVING_AVERAGES))
    averages = []
    for (window, color), col in zip(MOVING_AVERAGES.items(), toggles):
        # Colour key: the swatch above each toggle is the colour of its line in the chart and legend
        col.markdown(f'<span style="color:{color};font-size:1.4em" data-ma="{window}">━━</span>',
                     unsafe_allow_html=True)
        if col.checkbox(f"{window}-day", value=False, key=f"{prefix}ma{window}"):
            averages.append(window)
    volume_average = st.checkbox(f"Show {VOLUME_AVERAGE}-period average volume line", value=False,
                                 key=f"{prefix}vol_avg")
    st.plotly_chart(range_chart(code, bars, stock_ranges, view, tuple(averages), style, volume_average),
                    width="stretch", key=f"{prefix}chart")
    st.caption(f"Volume is summed per displayed period; RSI ({RSI_PERIOD}) uses the displayed period's closes, "
               "so weekly, monthly and yearly RSI differ from daily RSI.")
    st.dataframe(stock_ranges[list(table_columns)], hide_index=True, width="stretch")


def screener(ranges: pd.DataFrame, scores: pd.DataFrame, summary: dict):
    triggers = summary["return_triggers"]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Stocks analysed", f"{summary['processed']} / {summary['universe_size']}")
    c2.metric("Confirmed ranges", summary["ranges_total"])
    c3.metric("Short / long", f"{summary['ranges_by_horizon']['short']} / {summary['ranges_by_horizon']['long']}")
    c4.metric("Return triggers", "Fired" if triggers["any_fired"] else "None fired")
    if triggers["any_fired"]:
        st.warning("A return trigger from the Shape Brief fired: " +
                   ", ".join(k for k, v in triggers.items() if v and k != "any_fired"))

    f1, f2, f3 = st.columns([2, 2, 1])
    horizon = f1.selectbox("Horizon", ["short", "long"], format_func=HORIZON_LABELS.get, key="horizon")
    trend = f2.selectbox("Trend at confirmation", list(TREND_FILTERS), key="trend")
    show_all = f3.checkbox("Show insufficient evidence", value=False, key="show_all")

    table = screener_table(ranges, scores, horizon, trend, show_all)
    st.caption(
        "Reliability score = Wilson lower bound (z = 1.645, the lower end of a two-sided 90% interval) "
        "of the pooled post-confirmation hold rate. Ties break on time in range, then number of ranges. "
        "Fewer than 2 tests = insufficient evidence."
    )
    st.dataframe(
        table, hide_index=True, width="stretch",
        column_config={
            "Reliability score": st.column_config.NumberColumn(format="%.3f"),
            "Hold rate": st.column_config.NumberColumn(format="percent"),
            "Time in range": st.column_config.NumberColumn(format="percent"),
            "Latest support": st.column_config.NumberColumn(format="%.3f"),
            "Latest resistance": st.column_config.NumberColumn(format="%.3f"),
        },
    )
    if table.empty:
        st.info("No stocks match these filters.")
    else:
        stock_detail(ranges, table, horizon, trend)
    with st.expander("Skipped stocks and data coverage"):
        st.write(f"Data coverage: {summary['data_coverage']:.1%} of the universe.")
        st.dataframe(pd.DataFrame(summary["skipped_stocks"]), hide_index=True, width="stretch")
    settings_panel(summary)


def intact_ranges(ranges: pd.DataFrame, scores: pd.DataFrame, stocks: pd.DataFrame,
                  recent_days: int | None) -> pd.DataFrame:
    """Ranges still open, with each company's record over all its ranges on that horizon."""
    table = ranges[ranges["status"] == "open"].copy()
    table["days_since"] = table["active_days"] - 1
    if recent_days is not None:
        table = table[table["days_since"] < recent_days]
    record = scores.loc[scores["trend_filter"] == "all", ["asx_code", "horizon", "score", "hold_rate", "tests", "ranges"]]
    record = record.rename(columns={"score": "stock_score", "hold_rate": "stock_hold_rate",
                                    "tests": "stock_tests", "ranges": "stock_ranges"})
    table = table.merge(record, on=["asx_code", "horizon"], how="left")
    close = table["asx_code"].map(stocks.set_index("asx_code")["last_close"])
    table["position"] = (close - table["support"]) / (table["resistance"] - table["support"])
    table["company_name"] = table["asx_code"].map(load_names())
    return table.sort_values(["confirmation_date", "asx_code"], ascending=[False, True]).reset_index(drop=True)


def _pick(event, key: str, codes: list[str]):
    """A newly clicked row selects its stock; the most recent click in any table wins."""
    rows = list(event.selection.rows)
    if rows == st.session_state.get(f"{key}_prev", []):
        return
    st.session_state[f"{key}_prev"] = rows
    if rows and rows[0] < len(codes):
        st.session_state["wl_stock"] = codes[rows[0]]


def watch_table(caption: str, table: pd.DataFrame, columns: dict, key: str, column_config: dict):
    st.caption(f"{len(table)} {caption}")
    event = st.dataframe(
        table[list(columns)].rename(columns=columns), hide_index=True, width="stretch", key=key,
        on_select="rerun", selection_mode="single-row", column_config=column_config,
    )
    _pick(event, key, table["asx_code"].tolist())


def live_watchlist(ranges: pd.DataFrame, scores: pd.DataFrame):
    stocks = load_watchlist(str(PRICES_DIR), _prices_stamp())
    if stocks.empty:
        st.info("No usable price history in the price cache.")
        return
    as_of = stocks["price_date"].max()
    older = int((stocks["price_date"] < as_of).sum())
    st.subheader(f"Prices as of {as_of}")
    st.caption("From the cached prices; nothing is downloaded."
               + (f" {older} stock(s) have older last prices." if older else ""))

    names = load_names()
    stocks = stocks.assign(company_name=stocks["asx_code"].map(names),
                           in_index=stocks["asx_code"].map(load_in_index()))
    pct = st.column_config.NumberColumn(format="percent")
    price = st.column_config.NumberColumn(format="%.3f")

    # Panel labels stay fixed (counts go inside), so a collapsed panel stays collapsed when its rows change
    with st.expander("52 wk AVG", expanded=True):
        closeness = st.columns([2, 3])[0].slider("Within this % of the 52-week high or low", 0.5, 10.0,
                                                 WATCHLIST_CLOSENESS, 0.5, key="wl_closeness") / 100
        with st.expander("Near 52-week high", expanded=True):
            near_high = stocks[stocks["pct_from_high"] >= -closeness]
            watch_table("stocks", near_high.sort_values(["pct_from_high", "asx_code"], ascending=[False, True]),
                        NEAR_HIGH_COLUMNS, "wl_near_high",
                        {"From high": pct, "Last close": price, "52-week high": price})
        with st.expander("Near 52-week low", expanded=True):
            near_low = stocks[stocks["pct_from_low"] <= closeness]
            watch_table("stocks", near_low.sort_values(["pct_from_low", "asx_code"]),
                        NEAR_LOW_COLUMNS, "wl_near_low",
                        {"From low": pct, "Last close": price, "52-week low": price})
    with st.expander("Trend Alerts", expanded=True):
        alert_days = st.columns([2, 3])[0].slider("Trend alerts: entered within the last N trading days", 1,
                                                  watchlist.ALERT_WINDOW, WATCHLIST_ALERT_DAYS, key="wl_alert_days")
        alerts = stocks[stocks["days_ago"] < alert_days]
        watch_table("stocks moved into an uptrend or downtrend",
                    alerts.assign(days_ago=alerts["days_ago"].astype(int)).sort_values(["days_ago", "asx_code"]),
                    ALERT_COLUMNS, "wl_alerts", {"Last close": price})
    with st.expander("Current Detected Ranges", expanded=True):
        c1, c2, _ = st.columns([2, 2, 3])
        recent_only = c1.toggle("Recently confirmed only", value=False, key="wl_recent",
                                help="Only intact ranges confirmed within the set number of trading days.")
        recent_days = c2.number_input("Confirmed within (trading days)", min_value=1, value=WATCHLIST_RECENT_DAYS,
                                      step=5, key="wl_recent_days", disabled=not recent_only)
        watch_table("confirmed ranges not yet broken out",
                    intact_ranges(ranges, scores, stocks, recent_days if recent_only else None),
                    INTACT_COLUMNS, "wl_intact",
                    {"Support": price, "Resistance": price, "Position in range": pct,
                     "Reliability score": st.column_config.NumberColumn(format="%.3f"), "Hold rate": pct})

    code = st.session_state.get("wl_stock")
    if code is None:
        st.info("Click a row in any table above to see that stock's chart.")
        return
    st.subheader(f"{code} - {names.get(code, '')}")
    stock_chart(code, ranges[ranges["asx_code"] == code], prefix="wl_", table_columns=["horizon", *RANGE_TABLE_COLUMNS])


def main():
    st.set_page_config(page_title="ASX Range Scanner", layout="wide")
    st.title("ASX 300 range scanner")
    summary_path = RESULTS_DIR / "run_summary.json"
    if not summary_path.exists():
        st.warning("No results yet. Run `python -m rangescan run` from the project folder, then reload.")
        return
    ranges, scores, summary = load_results(str(RESULTS_DIR), _stamp(summary_path))
    screener_tab, watchlist_tab, backtest_tab = st.tabs(["Research screener", "Live watchlist", "Strategy backtest"])
    with screener_tab:
        screener(ranges, scores, summary)
    with watchlist_tab:
        live_watchlist(ranges, scores)
    with backtest_tab:
        st.info("Strategy backtest: coming in a later slice. It will simulate buying near support and "
                "selling near resistance after confirmation, with stops and trading costs.")


main()
