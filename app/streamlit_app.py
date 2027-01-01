"""ASX 300 range scanner: Research screener, Live watchlist, Strategy backtest.

Run from the project folder:  streamlit run app/streamlit_app.py
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rangescan import chartdata, data, download, pipeline, selfupdate, watchlist  # noqa: E402
from rangescan.indicators import (  # noqa: E402
    TREND_FLAT_BAND, TREND_NAMES, TREND_WINDOWS, best_fit, fit_change, magnitude_cuts, rsi, sma, trend_label,
    trend_state,
)
from rangescan.settings import (  # noqa: E402
    ADJUSTABLE_MINIMUMS, NAMED_OPTIONS, PROJECT_ROOT, SHORT_MAX_SPAN, STRICT_MIN_SPAN_DAYS, STRICT_MIN_TOUCHES,
    from_options, load_defaults,
)
from rangescan.strategies import REGISTRY  # noqa: E402
from rangescan.strategies.base import (  # noqa: E402
    EXIT_SETTINGS, FIGURES, days_held_step, days_held_table, load_inputs, net_profit, select, split_table,
    stock_table, summarise,
)

RESULTS_DIR = Path(os.environ.get("RANGESCAN_RESULTS_DIR", pipeline.DEFAULT_OUT))
PRICES_DIR = Path(os.environ.get("RANGESCAN_PRICES_DIR", data.DEFAULT_PRICES_DIR))

ALL_INDUSTRIES = "All industries"
LONG_HORIZON_LABEL = "Long (250+ trading days)"
# Candle views regroup the daily bars for display only; detection always uses daily bars.
CHART_VIEWS = {"Daily": None, "Weekly": "W-FRI", "Monthly": "ME", "Yearly": "YE"}
CHART_STYLES = ("Candles", "Line", "Both")
CLOSE_LINE_COLOR = "#37474f"
UP_COLOR, DOWN_COLOR = "#26a69a", "#ef5350"
VOLUME_AVERAGE = 20
RSI_PERIOD = 14
MARKER_COLOR = "#212121"   # the dotted vertical lines placed by clicking the chart
# A line-only trace cannot be selected by a click, so lines that must take clicks carry invisible markers
CLICK_MARKERS = dict(marker=dict(size=2, opacity=0), selected=dict(marker=dict(opacity=0)),
                     unselected=dict(marker=dict(opacity=0)))
# Date axis labels by how far the axis is zoomed: the label changes from days to months to years
DATE_TICK_FORMATS = [
    dict(dtickrange=[None, 604800000], value="%d %b %Y"),
    dict(dtickrange=[604800000, "M1"], value="%d %b '%y"),
    dict(dtickrange=["M1", "M12"], value="%b %Y"),
    dict(dtickrange=["M12", None], value="%Y"),
]
MOVING_AVERAGES = {20: "#6a1b9a", 50: "#ef6c00", 200: "#00838f"}
FIT_COLORS = {"6 months": "#8d6e63", "12 months": "#212121"}
OPTION_HELP = {
    "swing_strength": "Bars on each side that make a swing high or low",
    "tolerance_atr": "Touch and breakout tolerance, as a multiple of 14-day ATR",
    "min_inside_share": "Share of closes that must stay inside the band",
    "breakout_closes": "Consecutive closes beyond a level that count as a breakout",
    "reset_atr": "Move away from a level (in ATR) before another touch or test counts",
    "min_width_atr": "Minimum range width, as a multiple of 14-day ATR",
    "min_span_days": "Minimum trading days between the first and last confirming touch of a short range",
}
# Allowed (min, max) for options that are not simply "at least 1"
OPTION_BOUNDS = {"min_span_days": (STRICT_MIN_SPAN_DAYS, SHORT_MAX_SPAN)}
TABLE_COLUMNS = {
    "rank": "Rank", "asx_code": "Code", "company_name": "Company", "industry": "Industry",
    "score": "Reliability score",
    "hold_rate": "Hold rate", "holds": "Holds", "tests": "Tests", "ranges": "Ranges",
    "time_in_range": "Time in range", "open_ranges": "Open now", "latest_support": "Latest support",
    "latest_resistance": "Latest resistance", "latest_status": "Latest status",
    "high_52w": "52-week high", "low_52w": "52-week low",
    "trend_6m": "6 months Trend", "trend_12m": "12 months Trend", "trend_now": "Current Trend",
}
RANGE_TABLE_COLUMNS = [
    "range_no", "support", "resistance", "width_pct", "first_touch_date", "confirmation_date",
    "trend_at_confirmation", "share_uptrend", "share_downtrend", "share_sideways",
    "tests", "holds", "hold_rate", "status", "end_date", "excused_exdiv_dates",
]
# Watchlist defaults: closeness to the 52-week high or low (%), trend-alert window, the
# 'Recently confirmed only' window and the 'Include recent breakouts' window (trading days)
WATCHLIST_CLOSENESS = 2.0
WATCHLIST_ALERT_DAYS = 5
WATCHLIST_TREND_DAYS = 5
WATCHLIST_RECENT_DAYS = 60
WATCHLIST_BROKEN_DAYS = 60
RANGE_STATUS = {"open": "Open", "broken_up": "Broke up", "broken_down": "Broke down"}
NEAR_HIGH_COLUMNS = {
    "asx_code": "Code", "company_name": "Company", "in_index": "In index now", "last_close": "Last close",
    "high_52w": "52-week high", "pct_from_high": "From high", "trend": "Current Trend",
}
NEAR_LOW_COLUMNS = {
    "asx_code": "Code", "company_name": "Company", "in_index": "In index now", "last_close": "Last close",
    "low_52w": "52-week low", "pct_from_low": "From low", "trend": "Current Trend",
}
ALERT_COLUMNS = {
    "asx_code": "Code", "company_name": "Company", "new_trend": "New trend", "entry_date": "Entered",
    "days_ago": "Trading days ago", "previous_trend": "Previous trend", "trend": "Current Trend",
    "last_close": "Last close", "breakout_near_entry": "Breakout near entry", "range_horizon": "Range",
    "range_status": "Range status", "range_support": "Support", "range_resistance": "Resistance",
    "range_confirmed": "Range confirmed", "range_end": "Broke out",
}
INTACT_COLUMNS = {
    "asx_code": "Code", "company_name": "Company", "horizon": "Horizon", "status": "Status", "support": "Support",
    "resistance": "Resistance", "confirmation_date": "Confirmed", "days_since": "Trading days since",
    "end_date": "Broke out", "position": "Position in range", "stock_score": "Reliability score",
    "stock_hold_rate": "Hold rate", "stock_tests": "Tests", "stock_ranges": "Ranges",
}
# Backtest defaults: dollars invested in every trade, and cost per side (%)
BACKTEST_AMOUNT = 10_000
BACKTEST_COST = 0.2
TRADE_TABLE_COLUMNS = {
    "trade_id": "Trade", "entry_date": "Entry date", "entry_price": "Entry price", "exit_date": "Exit date",
    "exit_price": "Exit price", "exit_reason": "Exit reason", "days_held": "Days held", "net": "Net profit ($)",
}
FIGURE_FORMATS = {
    "net": "dollar", "win_rate": "percent", "avg_return": "percent", "total_return": "percent",
    "max_drawdown": "dollar", "time_in_market": "percent", "hold_net": "dollar", "hold_return": "percent",
}


def horizon_labels(summary: dict) -> dict:
    """Horizon names, with the short range's span taken from the settings the results used."""
    span = summary.get("settings", {}).get("min_span_days", STRICT_MIN_SPAN_DAYS)
    return {"short": f"Short ({span}-{SHORT_MAX_SPAN} trading days)", "long": LONG_HORIZON_LABEL}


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
def load_industries() -> dict:
    universe = data.load_universe()
    return dict(zip(universe["asx_code"], universe["industry"]))


@st.cache_data(show_spinner=False)
def load_in_index() -> dict:
    universe = data.load_universe()
    return dict(zip(universe["asx_code"], universe["in_current_index"]))


@st.cache_data(show_spinner=False)
def load_bars(code: str) -> pd.DataFrame | None:
    # Charts also cover stocks with too little history to analyse, so no minimum number of days
    cleaned, _, _ = pipeline.load_clean(PRICES_DIR, code, min_days=1)
    return cleaned


@st.cache_data(show_spinner=False)
def load_lookup_codes(prices_dir: str, stamp: float) -> list[str]:
    """Every universe stock that has a price file, whether or not it could be analysed."""
    return [c for c in data.load_universe()["asx_code"] if data.price_path(prices_dir, c).exists()]


def _prices_stamp() -> float:
    return max((p.stat().st_mtime for p in PRICES_DIR.glob("*.csv")), default=0.0)


@st.cache_data(show_spinner=False)
def load_watchlist(prices_dir: str, stamp: float) -> pd.DataFrame:
    return watchlist.build(data.load_universe()["asx_code"], prices_dir)


@st.cache_data(show_spinner=False)
def load_range_ages(ranges: pd.DataFrame, prices_dir: str, stamp: float) -> pd.DataFrame:
    return watchlist.range_ages(ranges, prices_dir)


@st.cache_data(show_spinner=False)
def load_trend_history(prices_dir: str, stamp: float) -> pd.DataFrame:
    return watchlist.trend_history(data.load_universe()["asx_code"], prices_dir)


def _backtest_stamps() -> tuple[float, float, float]:
    return _prices_stamp(), _stamp(RESULTS_DIR / "ranges.csv"), _stamp(RESULTS_DIR / "run_summary.json")


@st.cache_resource(show_spinner=False, max_entries=1)
def load_backtest_inputs(prices_dir: str, results_dir: str, stamps: tuple):
    """Cleaned bars, ranges and run settings shared by every strategy (read only, so not copied per run)."""
    return load_inputs(prices_dir, results_dir)


@st.cache_data(show_spinner=False, max_entries=32)
def load_trades(key: str, params: tuple, prices_dir: str, results_dir: str, stamps: tuple):
    """One strategy's trades and holdings for one set of its settings."""
    return REGISTRY[key].simulate(load_backtest_inputs(prices_dir, results_dir, stamps), dict(params))


PRICE_STAT_COLUMNS = ["high_52w", "low_52w", "trend_6m", "trend_12m", "trend_now"]


@st.cache_data(show_spinner=False)
def load_price_stats(prices_dir: str, stamp: float) -> pd.DataFrame:
    """52-week high and low and the trend labels for every stock with a price file.

    Uses the same cleaned bars as the charts. The 6 and 12 month trends come from the
    gradient of a best-fit line, graded slight, moderate or high by percentiles taken
    across all the stocks; the current trend is the 20/50/200-day order.
    """
    rows = []
    for code in load_lookup_codes(prices_dir, stamp):
        bars, _, _ = pipeline.load_clean(Path(prices_dir), code, min_days=1)
        if bars is None:
            continue
        close = bars["close"].to_numpy(dtype=float)
        levels = watchlist.snapshot(bars)
        rows.append({
            "asx_code": code, "high_52w": levels["high_52w"], "low_52w": levels["low_52w"],
            "change_6m": fit_change(close, TREND_WINDOWS["6 months"]),
            "change_12m": fit_change(close, TREND_WINDOWS["12 months"]),
            "trend_now": TREND_NAMES[int(trend_state(close)[-1])],
        })
    stats = pd.DataFrame(rows, columns=["asx_code", "high_52w", "low_52w", "change_6m", "change_12m", "trend_now"])
    stats = stats.set_index("asx_code")
    for window in ("6m", "12m"):
        cuts = magnitude_cuts(stats[f"change_{window}"])
        stats[f"trend_{window}"] = [trend_label(change, cuts) for change in stats[f"change_{window}"]]
    return stats


def screener_table(ranges: pd.DataFrame, scores: pd.DataFrame, horizon: str) -> pd.DataFrame:
    """One row per stock with a price file: ranked stocks first, then those with too little history to rank."""
    scored = scores[(scores["horizon"] == horizon) & (scores["trend_filter"] == "all")].set_index("asx_code")
    latest = (ranges[ranges["horizon"] == horizon].sort_values("confirmation_date")
              .groupby("asx_code").tail(1).set_index("asx_code"))
    codes = load_lookup_codes(str(PRICES_DIR), _prices_stamp())
    stats = load_price_stats(str(PRICES_DIR), _prices_stamp())
    table = scored.reindex(codes).rename_axis("asx_code").reset_index()
    table["latest_support"] = table["asx_code"].map(latest["support"])
    table["latest_resistance"] = table["asx_code"].map(latest["resistance"])
    table["latest_status"] = table["asx_code"].map(latest["status"])
    for col in PRICE_STAT_COLUMNS:
        table[col] = table["asx_code"].map(stats[col])
    table["company_name"] = table["asx_code"].map(load_names())
    table["industry"] = table["asx_code"].map(load_industries())
    for col in ("rank", "holds", "tests", "ranges", "open_ranges"):
        table[col] = table[col].astype("Int64")   # whole numbers, blank for stocks that were not analysed
    table = table.sort_values(["rank", "asx_code"], na_position="last")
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
                volume_average: bool = False, week52: dict | None = None,
                fits: tuple[str, ...] = (), fit_labels: dict | None = None,
                trades: pd.DataFrame | None = None, markers: tuple = (), volume_full: bool = False,
                date_range: tuple | None = None) -> go.Figure:
    """Price, volume and RSI panels on one shared date axis.

    `markers` are dates drawn as dotted vertical lines through all three panels.
    `volume_full` autoscales the volume axis to the biggest bar instead of stopping it just
    above the typical bars (see chartdata.volume_cap). `date_range` (start, end) shows only that
    window, with the price and volume axes fitted to the bars inside it.
    """
    shown = candles(bars, view)
    visible = chartdata.visible_bars(shown, date_range)
    fig = make_subplots(rows=3, cols=1, shared_xaxes=True, row_heights=[0.6, 0.2, 0.2], vertical_spacing=0.06)
    if style in ("Candles", "Both"):
        # A click can only select points of traces Plotly can select, and a candlestick is not one of
        # them (the click would select nothing and grey the candles out). So the candles take no hover
        # or click, and an invisible marker on each period's close carries the tooltip and the click.
        fig.add_trace(go.Candlestick(
            x=shown["date"], open=shown["open"], high=shown["high"], low=shown["low"], close=shown["close"],
            name=code, showlegend=False, hoverinfo="skip",
        ), row=1, col=1)
        fig.add_trace(go.Scatter(
            x=shown["date"], y=shown["close"], mode="markers", name=code, showlegend=False, **CLICK_MARKERS,
            customdata=shown[["open", "high", "low", "close"]].to_numpy(),
            hovertemplate="open %{customdata[0]:.3f}  high %{customdata[1]:.3f}  low %{customdata[2]:.3f}  "
                          "close %{customdata[3]:.3f}<extra></extra>",
        ), row=1, col=1)
    if style in ("Line", "Both"):
        fig.add_trace(go.Scatter(
            x=shown["date"], y=shown["close"], mode="lines+markers", name="Close",
            line=dict(color=CLOSE_LINE_COLOR, width=1.5), **CLICK_MARKERS,
        ), row=1, col=1)
    for window in averages:
        # Same daily moving averages that define the trend labels, in every view
        fig.add_trace(go.Scatter(
            x=bars["date"], y=sma(bars["close"].to_numpy(dtype=float), window), mode="lines",
            name=f"{window}-day average", line=dict(color=MOVING_AVERAGES[window], width=1.5),
        ))
    if week52:
        # The watchlist's 52-week window: the highest high and lowest low of the last 250 trading days
        window_start = bars["date"].iloc[-watchlist.WINDOW:].iloc[0]
        for level, name, color in ((week52["high"], "52-week high", "#d81b60"),
                                   (week52["low"], "52-week low", "#3949ab")):
            fig.add_trace(go.Scatter(
                x=[window_start, bars["date"].iloc[-1]], y=[level, level], mode="lines", name=name,
                line=dict(color=color, width=2, dash="dash"),
                hovertemplate=f"{name} %{{y:.3f}}<extra></extra>",
            ))
    closes = bars["close"].to_numpy(dtype=float)
    for label in fits:
        # Best-fit line through the last N daily closes; its gradient gives that window's trend label
        window = TREND_WINDOWS[label]
        fit = best_fit(closes, window)
        if fit is None:
            continue
        start, slope, change = fit
        fig.add_trace(go.Scatter(
            x=[bars["date"].iloc[-window], bars["date"].iloc[-1]], y=[start, start + slope * (window - 1)],
            mode="lines", name=f"{label} best fit: {(fit_labels or {}).get(label, 'unlabelled')} ({change:+.1%})",
            line=dict(color=FIT_COLORS[label], width=2.5, dash="dashdot"),
            hovertemplate=f"{label} best fit %{{y:.3f}}<extra></extra>",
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
                hovertemplate=f"{name} %{{y:.3f}}<extra>{r.horizon} range {r.range_no}</extra>",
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
    if trades is not None and len(trades):
        # Backtest trades at their fill prices, and each trade's stop level while it was open
        fig.add_trace(go.Scatter(
            x=pd.to_datetime(trades["entry_date"]), y=trades["entry_price"], mode="markers", name="Buy",
            text=trades["trade_id"], hovertemplate="Buy %{y:.3f}<extra>%{text}</extra>",
            marker=dict(symbol="arrow-up", color="#00897b", size=14, line=dict(color="#004d40", width=1)),
        ))
        fig.add_trace(go.Scatter(
            x=pd.to_datetime(trades["exit_date"]), y=trades["exit_price"], mode="markers", name="Sell",
            text=trades["exit_reason"], hovertemplate="Sell %{y:.3f}: %{text}<extra></extra>",
            marker=dict(symbol="arrow-down", color="#6d4c41", size=14, line=dict(color="#3e2723", width=1)),
        ))
        for i, t in enumerate(trades.dropna(subset=["stop"]).itertuples()):
            fig.add_trace(go.Scatter(
                x=[pd.Timestamp(t.entry_date), pd.Timestamp(t.exit_date)], y=[t.stop, t.stop], mode="lines",
                name="Stop", legendgroup="Stop", showlegend=i == 0, line=dict(color="#ff6f00", width=1.5, dash="dot"),
                hovertemplate=f"Stop %{{y:.3f}}<extra>{t.trade_id}</extra>",
            ))

    # Volume panel: each displayed period's summed volume, optional average line
    fig.add_trace(go.Bar(
        x=shown["date"], y=shown["volume"], name="Volume", marker_color=volume_colours(shown),
        showlegend=False, hoverinfo="skip",
    ), row=2, col=1)
    cap = chartdata.volume_cap(visible["volume"], volume_full)
    # Bars under a pixel wide are unreliable to click, so an invisible marker per period takes the hover and click
    fig.add_trace(go.Scatter(
        x=shown["date"], y=shown["volume"].clip(upper=cap) if cap is not None else shown["volume"], mode="markers",
        name="Volume", showlegend=False, **CLICK_MARKERS, customdata=shown["volume"],
        hovertemplate="%{customdata:,.0f}<extra></extra>",
    ), row=2, col=1)
    if cap is not None:
        # One huge day must not flatten the rest: stop the axis above the typical bars and label the spikes
        fig.update_yaxes(range=[0, cap], row=2, col=1)
        spikes = chartdata.volume_spikes(visible, cap)
        for d, v in zip(spikes["date"], spikes["volume"]):
            fig.add_annotation(x=d, y=cap, row=2, col=1, text=f"{chartdata.compact_number(v)} ▲", showarrow=False,
                               yanchor="top", font=dict(size=10), bgcolor="rgba(255,255,255,0.7)")
    if volume_average:
        fig.add_trace(go.Scatter(
            x=shown["date"], y=shown["volume"].rolling(VOLUME_AVERAGE).mean(), mode="lines",
            name=f"{VOLUME_AVERAGE}-period average volume", line=dict(color="#455a64", width=1.5),
        ), row=2, col=1)

    # RSI panel on the displayed period's closes, with 70 / 30 reference lines
    fig.add_trace(go.Scatter(
        x=shown["date"], y=rsi(shown["close"].to_numpy(dtype=float), RSI_PERIOD), mode="lines+markers",
        name=f"RSI ({RSI_PERIOD})", line=dict(color="#5e35b1", width=1.5), **CLICK_MARKERS,
    ), row=3, col=1)
    edges = [shown["date"].iloc[0], shown["date"].iloc[-1]]
    for level, name in ((70, "RSI 70 (overbought)"), (30, "RSI 30 (oversold)")):
        fig.add_trace(go.Scatter(
            x=edges, y=[level, level], mode="lines", name=name, showlegend=False,
            line=dict(color="#9e9e9e", dash="dash", width=1), hoverinfo="skip",
        ), row=3, col=1)

    fig.update_yaxes(title_text="Price", row=1, col=1)
    fig.update_yaxes(title_text="Volume", tickformat="~s", hoverformat=",.0f", row=2, col=1)
    fig.update_yaxes(title_text=f"RSI ({RSI_PERIOD})", range=[0, 100], row=3, col=1)
    fig.update_yaxes(automargin=True)   # keep the tick labels of every panel inside the figure

    # Dates on every panel, with a small tick for each month between the labelled ones
    fig.update_xaxes(
        showticklabels=True, ticks="outside", ticklen=6, tickangle=0, tickformatstops=DATE_TICK_FORMATS,
        minor=dict(dtick="M1", ticks="outside", ticklen=3, showgrid=False),
        hoverformat="%a %d %b %Y", showspikes=True, spikemode="across", spikesnap="cursor", spikedash="dot",
        spikethickness=1, spikecolor="#757575",
    )
    first, last = shown["date"].iloc[0], shown["date"].iloc[-1]
    half_bar = shown["date"].diff().median() / 2 if len(shown) > 1 else pd.Timedelta(days=1)
    if date_range is None or visible.empty:
        fig.update_xaxes(range=[first - half_bar, last + half_bar])
    else:
        start, end = (pd.Timestamp(d) for d in date_range)
        fig.update_xaxes(range=[start - half_bar, end + half_bar])
        fig.update_yaxes(range=chartdata.price_axis(visible), row=1, col=1)
    for stamp in sorted(pd.Timestamp(m) for m in markers):
        if first <= stamp <= last:
            fig.add_vline(x=stamp, row="all", col=1, line=dict(color=MARKER_COLOR, width=1.5, dash="dot"))
            fig.add_annotation(x=stamp, y=1, xref="x", yref="y domain", text=stamp.strftime("%d %b %Y"),
                               showarrow=False, xanchor="left", yanchor="top", font=dict(size=10, color=MARKER_COLOR),
                               bgcolor="rgba(255,255,255,0.7)")
    # Clicking a point selects it (that is how the app learns the clicked date); keep every
    # trace at full strength so a selection does not grey the chart out
    fig.for_each_trace(lambda t: t.update(unselected=dict(marker=dict(opacity=1)))
                       if isinstance(t, (go.Scatter, go.Bar)) and t.marker.opacity is None else None)
    fig.update_layout(
        height=860, margin=dict(l=10, r=10, t=30, b=40), xaxis_rangeslider_visible=False,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0), bargap=0.1,
        hovermode="x unified", hoversubplots="axis", clickmode="event+select", dragmode="zoom",
        # A click redraws the chart; the zoom stays unless the stock or the view changes
        uirevision=f"{code}|{view}|{date_range}",
    )
    return fig


def settings_panel(summary: dict):
    active = summary.get("settings", {})
    with st.expander("Detection settings and re-run"):
        st.caption(
            f"Fixed Strict rules: at least {STRICT_MIN_TOUCHES} touches per side, and the touches "
            f"must span at least {STRICT_MIN_SPAN_DAYS} trading days (min_span_days can be raised). "
            "Current results used: "
            + ", ".join(f"{k} = {active.get(k)}" for k in (*NAMED_OPTIONS, *ADJUSTABLE_MINIMUMS))
        )
        defaults = load_defaults()
        values = {}
        cols = st.columns(3)
        for i, name in enumerate((*NAMED_OPTIONS, *ADJUSTABLE_MINIMUMS)):
            default = getattr(defaults, name)
            with cols[i % 3]:
                if isinstance(default, int):
                    low, high = OPTION_BOUNDS.get(name, (1, None))
                    values[name] = st.number_input(name, min_value=low, max_value=high, value=int(default), step=1,
                                                   help=OPTION_HELP[name], key=f"opt_{name}")
                else:
                    values[name] = st.number_input(name, min_value=0.01, value=float(default), step=0.05,
                                                   help=OPTION_HELP[name], key=f"opt_{name}")
        if st.button("Re-run analysis with these settings", key="rerun", disabled=price_job_running(),
                     help="Unavailable while prices are being updated"):
            try:
                settings = from_options(values)
            except ValueError as err:
                st.error(str(err))
                return
            with st.spinner("Analysing the universe (about 30 seconds)..."):
                pipeline.run(settings, out_dir=RESULTS_DIR, prices_dir=PRICES_DIR)
            st.cache_data.clear()
            st.rerun()


def stock_detail(ranges: pd.DataFrame, table: pd.DataFrame, summary: dict):
    codes = table["Code"].tolist()
    # The first visit starts on the top-ranked row; after that the choice stays when the horizon changes
    # (or the industry, when the stock is in it)
    if st.session_state.get("stock") not in codes:
        st.session_state["stock"] = codes[0]
    code = st.selectbox("Stock", sorted(codes), key="stock", format_func=lambda c: f"{c} - {load_names().get(c, '')}",
                        help="Any stock in the table above. Type a code or name to search.")
    skipped = {s["asx_code"]: s["reason"] for s in summary["skipped_stocks"]}
    if code in skipped:
        st.caption(f"{code} was not analysed ({skipped[code]}), so it has no ranges or reliability score.")
    elif table.loc[table["Code"] == code, "Reliability score"].isna().all():
        st.caption(f"{code} has fewer than 2 tests on this horizon, so it has no reliability score.")
    # The chart draws the stock's ranges on both horizons, whichever one the table is showing
    stock_chart(code, ranges[ranges["asx_code"] == code], table_columns=["horizon", *RANGE_TABLE_COLUMNS])


def add_clicked_marker(prefix: str, shown: pd.DataFrame) -> None:
    """Turn the chart's latest click into a marker date, once per click.

    The chart hovers by date across all three panels, so a click anywhere selects the bar at
    that date, and Streamlit keeps that selection until the next click. The date is snapped to
    a displayed bar and added to the markers. Clicking the same bar again only deselects it,
    which adds nothing; markers are removed in the list under the chart.
    """
    state = st.session_state.get(f"{prefix}chart")
    points = list((state or {}).get("selection", {}).get("points", [])) if state else []
    seen = tuple(str(p.get("x")) for p in points)
    if seen == st.session_state.get(f"{prefix}marker_click"):
        return
    st.session_state[f"{prefix}marker_click"] = seen
    xs = [p["x"] for p in points if p.get("x") is not None]
    if not xs:
        return
    stamp = str(chartdata.snap_to_bar(shown["date"], xs[0]))
    marked = list(st.session_state.get(f"{prefix}markers", []))
    if stamp not in marked:
        st.session_state[f"{prefix}markers"] = sorted(marked + [stamp])


def _clear_markers(key: str) -> None:
    st.session_state[key] = []


def marker_panel(prefix: str, shown: pd.DataFrame, markers: list[str]) -> None:
    """The marker list, a clear button, and the chart's values at each marker."""
    key = f"{prefix}markers"
    c1, c2 = st.columns([5, 1], vertical_alignment="bottom")
    c1.multiselect("Chart markers", options=markers, key=key, format_func=lambda s: pd.Timestamp(s).strftime("%d %b %Y"),
                   placeholder="Click the chart to place a dotted vertical marker",
                   help="A click draws a dotted vertical line through the price, volume and RSI panels at that date. "
                        "Remove a marker here. Markers stay when you change stock, so the same dates can be compared.")
    c2.button("Clear markers", key=f"{prefix}markers_clear", disabled=not markers, on_click=_clear_markers, args=(key,))
    if not markers:
        return
    table = chartdata.marker_rows(shown, rsi(shown["close"].to_numpy(dtype=float), RSI_PERIOD), markers)
    table["date"] = table["date"].dt.strftime("%d %b %Y")
    st.dataframe(
        table.rename(columns={"date": "Marker", "close": "Close", "volume": "Volume", "rsi": f"RSI ({RSI_PERIOD})",
                              "change": "Close change from previous marker", "days": "Days from previous marker"}),
        hide_index=True, width="stretch", key=f"{prefix}marker_table",
        column_config={"Close": st.column_config.NumberColumn(format="%.3f"),
                       "Volume": st.column_config.NumberColumn(format="%d"),
                       f"RSI ({RSI_PERIOD})": st.column_config.NumberColumn(format="%.1f"),
                       "Close change from previous marker": st.column_config.NumberColumn(format="percent")},
    )


def stock_chart(code: str, stock_ranges: pd.DataFrame, prefix: str = "", table_columns=RANGE_TABLE_COLUMNS,
                trades: pd.DataFrame | None = None):
    """Chart controls, chart and range table for one stock.

    `prefix` keeps each tab's widget keys apart; the screener uses none. `trades`
    adds the backtest's buy and sell markers.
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
    w1, w2 = st.columns(2)
    volume_average = w1.checkbox(f"Show {VOLUME_AVERAGE}-period average volume line", value=False,
                                 key=f"{prefix}vol_avg")
    volume_full = w2.checkbox("Show full volume range", value=False, key=f"{prefix}vol_full",
                              help="Off: the volume axis stops just above the typical top bars, so one huge day "
                                   "cannot flatten the rest, and those days are labelled. On: scale to the biggest bar.")
    o1, o2, o3 = st.columns(3)
    week52 = None
    if o1.checkbox("Show 52-week high and low", value=False, key=f"{prefix}wk52",
                   help=f"Dashed lines at the highest high and lowest low of the last {watchlist.WINDOW} trading days."):
        levels = watchlist.snapshot(bars)
        week52 = {"high": levels["high_52w"], "low": levels["low_52w"]}
    fits = tuple(
        label for label, col in zip(TREND_WINDOWS, (o2, o3))
        if col.checkbox(f"Show {label.replace(' months', '-month')} best-fit line", value=False,
                        key=f"{prefix}fit{label.split()[0]}",
                        help=f"Straight best-fit line through the last {TREND_WINDOWS[label]} daily closes. "
                             f"Its gradient sets the {label} Trend label.")
    )
    # The legend shows the same label as the table's 6 / 12 months Trend columns
    stats = load_price_stats(str(PRICES_DIR), _prices_stamp())
    fit_labels = {label: stats[f"trend_{label.split()[0]}m"].get(code, "unlabelled") for label in fits}
    shown = candles(bars, view)
    # The window lives in the app's own state, so it stays put when a click redraws the chart
    # (a zoom made by dragging on the chart itself does not survive a click)
    full = (bars["date"].min().date(), bars["date"].max().date())
    window = full
    if full[0] < full[1]:   # a stock with a single day of prices has nothing to window
        window = st.slider("Date range", min_value=full[0], max_value=full[1], value=full, format="DD MMM YYYY",
                           key=f"{prefix}range_{code}",
                           help="Shows only these dates and fits the price and volume scales to them. "
                                "Dragging on the chart also zooms, but that zoom resets when you place a marker.")
    date_range = None if tuple(window) == full else tuple(window)
    visible = chartdata.visible_bars(shown, date_range)
    add_clicked_marker(prefix, shown)
    marker_key = f"{prefix}markers"
    markers = list(st.session_state.get(marker_key, []))
    st.plotly_chart(range_chart(code, bars, stock_ranges, view, tuple(averages), style, volume_average, week52, fits,
                                fit_labels, trades, tuple(markers), volume_full, date_range),
                    width="stretch", key=f"{prefix}chart", on_select="rerun", selection_mode="points")
    marker_panel(prefix, shown, markers)
    cap = chartdata.volume_cap(visible["volume"], volume_full)
    if cap is not None:
        st.caption(f"The volume axis stops at {chartdata.compact_number(cap)}, just above the typical top bars. "
                   f"{int((visible['volume'] > cap).sum())} bar(s) go above it; the biggest are labelled with their volume. "
                   "Tick \"Show full volume range\" to scale to the biggest bar.")
    closes = bars["close"].to_numpy(dtype=float)
    too_short = [label for label in fits if best_fit(closes, TREND_WINDOWS[label]) is None]
    if too_short:
        st.caption(f"Not enough history for the {' and '.join(too_short)} best-fit line "
                   f"({len(closes)} trading days of prices).")
    st.caption(f"Volume is summed per displayed period; RSI ({RSI_PERIOD}) uses the displayed period's closes, "
               "so weekly, monthly and yearly RSI differ from daily RSI.")
    st.dataframe(stock_ranges[list(table_columns)], hide_index=True, width="stretch")


def industry_picker() -> set[str] | None:
    """The industry chosen above the tabs, as its stock codes; None for all industries."""
    industries = load_industries()
    chosen = st.columns([2, 3])[0].selectbox(
        "Industry", [ALL_INDUSTRIES, *sorted(set(industries.values()))], key="industry",
        help="Show only one industry (ASX's GICS industry groups) in all three tabs.")
    return None if chosen == ALL_INDUSTRIES else {c for c, name in industries.items() if name == chosen}


def in_codes(table: pd.DataFrame, codes: set[str] | None, column: str = "asx_code") -> pd.DataFrame:
    """The rows for the chosen industry's stocks, or every row when no industry is chosen."""
    return table if codes is None else table[table[column].isin(codes)]


def screener(ranges: pd.DataFrame, scores: pd.DataFrame, summary: dict, industry: set[str] | None = None):
    triggers = summary["return_triggers"]
    analysed, listed = summary["processed"], summary["universe_size"]
    if industry is not None:
        ranges = in_codes(ranges, industry)
        analysed, listed = in_codes(scores, industry)["asx_code"].nunique(), len(industry)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Stocks analysed", f"{analysed} / {listed}")
    c2.metric("Confirmed ranges", len(ranges))
    c3.metric("Short / long", " / ".join(str(int((ranges["horizon"] == h).sum())) for h in ("short", "long")))
    c4.metric("Return triggers", "Fired" if triggers["any_fired"] else "None fired")
    if triggers["any_fired"]:
        st.warning("A return trigger from the Shape Brief fired: " +
                   ", ".join(k for k, v in triggers.items() if v and k != "any_fired"))

    horizon = st.columns([2, 3])[0].selectbox("Horizon", ["short", "long"], format_func=horizon_labels(summary).get,
                                              key="horizon")

    # Ranks and trend grades still compare each stock with the whole ASX 300
    table = in_codes(screener_table(ranges, scores, horizon), industry, "Code")
    st.caption(
        ("Every stock with a price file is listed. " if industry is None else
         "Only the chosen industry is listed; ranks and trend grades are still against every stock. ") +
        "Reliability score = Wilson lower bound (z = 1.645, the lower end "
        "of a two-sided 90% interval) of the pooled post-confirmation hold rate. Ties break on time in range, then "
        "number of ranges. Fewer than 2 tests = insufficient evidence: ranked last, with no score. Stocks with under "
        f"{pipeline.MIN_HISTORY_DAYS} trading days of history were not analysed, so their statistics are blank. "
        f"The 52-week high and low are from the last {watchlist.WINDOW} trading days. The 6 and 12 month trends come "
        f"from the gradient of a best-fit line through the last {TREND_WINDOWS['6 months']} and "
        f"{TREND_WINDOWS['12 months']} daily closes: sideways when the line moves less than "
        f"{TREND_FLAT_BAND:.0%} of the average price across the window, otherwise an uptrend or downtrend graded "
        "slight, moderate or high by which third of the stocks trending that way (by size of move) it falls in. "
        "Stocks with less history than the window are unlabelled. Current Trend is the 20/50/200-day order."
    )
    st.dataframe(
        table, hide_index=True, width="stretch",
        column_config={
            "Reliability score": st.column_config.NumberColumn(format="%.3f"),
            "Hold rate": st.column_config.NumberColumn(format="percent"),
            "Time in range": st.column_config.NumberColumn(format="percent"),
            "Latest support": st.column_config.NumberColumn(format="%.3f"),
            "Latest resistance": st.column_config.NumberColumn(format="%.3f"),
            "52-week high": st.column_config.NumberColumn(format="%.3f"),
            "52-week low": st.column_config.NumberColumn(format="%.3f"),
        },
    )
    if table.empty:
        st.info("No price files found for these stocks, so there are no stocks to list.")
    else:
        stock_detail(ranges, table, summary)
    with st.expander("Skipped stocks and data coverage"):
        st.write(f"Data coverage: {summary['data_coverage']:.1%} of the universe.")
        st.dataframe(pd.DataFrame(summary["skipped_stocks"]), hide_index=True, width="stretch")
    settings_panel(summary)


def detected_ranges(ranges: pd.DataFrame, scores: pd.DataFrame, stocks: pd.DataFrame,
                    recent_days: int | None, broken_days: int | None = None) -> pd.DataFrame:
    """Ranges still open, plus those that broke out within `broken_days`, with each
    company's record over all its ranges on that horizon.

    `ranges` carries the watchlist.range_ages columns; both windows count trading
    days back from the stock's last bar.
    """
    keep = ranges["status"] == "open"
    if broken_days is not None:
        keep |= ranges["end_days_ago"] < broken_days
    table = ranges[keep]
    if recent_days is not None:
        table = table[table["conf_days_ago"] < recent_days]
    table = table.assign(days_since=table["conf_days_ago"].astype("Int64"), status=table["status"].map(RANGE_STATUS))
    record = scores.loc[scores["trend_filter"] == "all", ["asx_code", "horizon", "score", "hold_rate", "tests", "ranges"]]
    record = record.rename(columns={"score": "stock_score", "hold_rate": "stock_hold_rate",
                                    "tests": "stock_tests", "ranges": "stock_ranges"})
    table = table.merge(record, on=["asx_code", "horizon"], how="left")
    close = table["asx_code"].map(stocks.set_index("asx_code")["last_close"]).astype(float)   # an empty table maps to text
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


def live_watchlist(ranges: pd.DataFrame, scores: pd.DataFrame, industry: set[str] | None = None):
    stocks = load_watchlist(str(PRICES_DIR), _prices_stamp())
    if stocks.empty:
        st.info("No usable price history in the price cache.")
        return
    as_of = stocks["price_date"].max()
    stocks, ranges = in_codes(stocks, industry), in_codes(ranges, industry)
    # Each industry has its own tables, so a row clicked in one is not left selected on another's stock
    suffix = "" if industry is None else f"_{st.session_state['industry']}"
    older = int((stocks["price_date"] < as_of).sum())
    st.subheader(f"Prices as of {as_of}")
    st.caption("From the downloaded prices; Update prices at the top fetches the latest."
               + (f" {older} stock(s) have older last prices." if older else ""))

    names = load_names()
    stocks = stocks.assign(company_name=stocks["asx_code"].map(names),
                           in_index=stocks["asx_code"].map(load_in_index()))
    aged = load_range_ages(ranges, str(PRICES_DIR), _prices_stamp())
    pct = st.column_config.NumberColumn(format="percent")
    price = st.column_config.NumberColumn(format="%.3f")

    # Panel labels stay fixed (counts go inside), so a collapsed panel stays collapsed when its rows change
    with st.expander("52 wk AVG", expanded=True):
        closeness = st.columns([2, 3])[0].slider("Within this % of the 52-week high or low", 0.5, 10.0,
                                                 WATCHLIST_CLOSENESS, 0.5, key="wl_closeness") / 100
        with st.expander("Near 52-week high", expanded=True):
            near_high = stocks[stocks["pct_from_high"] >= -closeness]
            watch_table("stocks", near_high.sort_values(["pct_from_high", "asx_code"], ascending=[False, True]),
                        NEAR_HIGH_COLUMNS, f"wl_near_high{suffix}",
                        {"From high": pct, "Last close": price, "52-week high": price})
        with st.expander("Near 52-week low", expanded=True):
            near_low = stocks[stocks["pct_from_low"] <= closeness]
            watch_table("stocks", near_low.sort_values(["pct_from_low", "asx_code"]),
                        NEAR_LOW_COLUMNS, f"wl_near_low{suffix}",
                        {"From low": pct, "Last close": price, "52-week low": price})
    with st.expander("Trend Alerts", expanded=True):
        trend_days = st.columns([2, 3])[0].slider("Trend alerts: trend changed from N trading days ago", 1,
                                                  watchlist.TREND_CHANGE_MAX, WATCHLIST_TREND_DAYS,
                                                  key="wl_trend_days")
        history = in_codes(load_trend_history(str(PRICES_DIR), _prices_stamp()), industry)
        changed = watchlist.trend_changes(history, trend_days)
        changed = changed.merge(stocks[["asx_code", "company_name", "last_close"]], on="asx_code", how="left")
        ago = f"{trend_days} trading {'day' if trend_days == 1 else 'days'} ago"
        st.caption("Stocks whose Current Trend (the 20/50/200-day order) is different now from "
                   f"{ago}, including moves to or from sideways.")
        watch_table(f"stocks whose trend changed from {ago}",
                    changed.sort_values(["trend_now", "asx_code"]),
                    {"asx_code": "Code", "company_name": "Company", "trend_then": f"Trend {ago}",
                     "trend_now": "Current Trend", "last_close": "Last close"},
                    f"wl_trend_changes{suffix}", {"Last close": price})
    # The panel that used to be called Trend Alerts: stocks that moved into an uptrend or downtrend,
    # with the range most relevant to each (its table and slider keep the wl_alerts / wl_alert_days keys)
    with st.expander("Range Alerts", expanded=True):
        alert_days = st.columns([2, 3])[0].slider("Range alerts: trend entered within the last N trading days", 1,
                                                  watchlist.ALERT_WINDOW, WATCHLIST_ALERT_DAYS, key="wl_alert_days")
        alerts = watchlist.alert_ranges(stocks[stocks["days_ago"] < alert_days], aged)
        st.caption(f"Range columns: the stock's breakout within {watchlist.NEAR_BREAKOUT} trading days either side "
                   "of the trend entry (Breakout near entry), otherwise its latest open range, otherwise its "
                   "latest breakout. Blank when the stock has no confirmed range.")
        watch_table("stocks moved into an uptrend or downtrend",
                    alerts.assign(days_ago=alerts["days_ago"].astype(int),
                                  range_status=alerts["range_status"].map(RANGE_STATUS),
                                  breakout_near_entry=alerts["breakout_near_entry"].str.capitalize())
                    .sort_values(["days_ago", "asx_code"]),
                    ALERT_COLUMNS, f"wl_alerts{suffix}", {"Last close": price, "Support": price, "Resistance": price})
    with st.expander("Current Detected Ranges", expanded=True):
        c1, c2, _ = st.columns([2, 2, 3])
        recent_only = c1.toggle("Recently confirmed only", value=False, key="wl_recent",
                                help="Only ranges confirmed within the set number of trading days.")
        recent_days = c2.number_input("Confirmed within (trading days)", min_value=1, value=WATCHLIST_RECENT_DAYS,
                                      step=5, key="wl_recent_days", disabled=not recent_only)
        b1, b2, _ = st.columns([2, 2, 3])
        with_broken = b1.toggle("Include recent breakouts", value=False, key="wl_broken",
                                help="Also list ranges that broke out within the set number of trading days.")
        broken_days = b2.number_input("Broke out within (trading days)", min_value=1, value=WATCHLIST_BROKEN_DAYS,
                                      step=5, key="wl_broken_days", disabled=not with_broken)
        watch_table("confirmed ranges not yet broken out" + (
                        f", or broken out within the last {broken_days} trading days" if with_broken else ""),
                    detected_ranges(aged, scores, stocks, recent_days if recent_only else None,
                                    broken_days if with_broken else None),
                    INTACT_COLUMNS, f"wl_intact{suffix}",
                    {"Support": price, "Resistance": price, "Position in range": pct,
                     "Reliability score": st.column_config.NumberColumn(format="%.3f"), "Hold rate": pct})

    code = st.session_state.get("wl_stock")
    if code is None or (industry is not None and code not in industry):
        st.info("Click a row in any table above to see that stock's chart.")
        return
    st.subheader(f"{code} - {names.get(code, '')}")
    stock_chart(code, ranges[ranges["asx_code"] == code], prefix="wl_", table_columns=["horizon", *RANGE_TABLE_COLUMNS])


def _strategy_state(strategy) -> dict:
    """One strategy's settings, switched-off stocks, unticked trades and filter ticks.

    Kept outside the widgets because Streamlit forgets the widgets of a strategy that
    is not on screen; this keeps them across picker changes and lets the comparison
    table read every strategy's ticks. Unticked trades belong to the settings they
    were ticked under (`ticks_for`), so new settings start with every trade ticked.
    """
    states = st.session_state.setdefault("bt_state", {})
    if strategy.key not in states:
        states[strategy.key] = {"params": strategy.defaults(), "off": set(), "unticked": set(), "ticks_for": None,
                                "filters": {f.column: set(f.values) for f in strategy.filters}}
    return states[strategy.key]


def _signature(strategy, params: dict) -> tuple:
    return tuple((s.key, params.get(s.key, s.default)) for s in strategy.all_settings)


def _seed(key: str, value):
    """A widget that was not on screen last run starts from the kept value."""
    if key not in st.session_state:
        st.session_state[key] = value


def _counted(strategy, trades: pd.DataFrame, state: dict) -> pd.Series:
    current = state["ticks_for"] == _signature(strategy, state["params"])
    return select(trades, state["off"], state["unticked"] if current else (), state["filters"])


def _figure_config(columns: dict) -> dict:
    return {label: st.column_config.NumberColumn(format=FIGURE_FORMATS[name])
            for name, label in columns.items() if name in FIGURE_FORMATS}


def _show(value: float, kind: str) -> str:
    if pd.isna(value):
        return "-"
    return f"{'-' if value < 0 else ''}${abs(value):,.2f}" if kind == "dollar" else f"{value:.1%}"


def _setting_widgets(strategy, settings, state: dict):
    for s, col in zip(settings, st.columns(max(len(settings), 3))):
        key = f"bt_{strategy.key}_{s.key}"
        _seed(key, state["params"].get(s.key, s.default))
        if s.options:
            state["params"][s.key] = col.selectbox(s.label, s.options, key=key, help=s.help)
        elif s.default is None:   # empty means off
            state["params"][s.key] = col.number_input(s.label, min_value=s.min_value, max_value=s.max_value,
                                                      value=None, step=s.step, key=key, help=s.help,
                                                      placeholder="Off")
        else:
            state["params"][s.key] = col.number_input(s.label, min_value=s.min_value, max_value=s.max_value,
                                                      step=s.step, key=key, help=s.help)


def strategy_settings(strategy, state: dict):
    """The strategy's declared settings, the shared profit and loss exits, and its filter tick boxes."""
    if strategy.settings:
        _setting_widgets(strategy, strategy.settings, state)
    st.caption("Profit and loss exits, on top of the strategy's own exit (empty means off). A position sells "
               "during the day at the level, or at the open when the price gaps past it; when one day reaches "
               "both, the stop-loss is taken; on the entry day only the stop-loss can trigger.")
    _setting_widgets(strategy, EXIT_SETTINGS, state)
    for f in strategy.filters:
        st.caption(f"{f.label}: trades count only when their value is ticked")
        ticked = set()
        for value, col in zip(f.values, st.columns(len(f.values))):
            key = f"bt_{strategy.key}_{f.column}_{value}"
            _seed(key, value in state["filters"][f.column])
            if col.checkbox(value, key=key):
                ticked.add(value)
        state["filters"][f.column] = ticked


def stock_panels(strategy, trades: pd.DataFrame, state: dict, amount: float, cost: float):
    """One collapsed panel per stock with trades: a switch for the stock and a tick box per trade."""
    names = load_names()
    tag = hashlib.md5(repr(state["ticks_for"]).encode()).hexdigest()[:8]   # new settings, new tick tables
    shown = trades.assign(net=net_profit(trades["entry_price"], trades["exit_price"], amount, cost))
    columns = {**TRADE_TABLE_COLUMNS, **dict(strategy.columns)}
    off, unticked = set(), set()
    for code, group in shown.groupby("asx_code", sort=True):
        # Fixed label, so an opened panel stays open while its figures change
        with st.expander(f"{code} - {names.get(code, '')}", expanded=False):
            on_key = f"bt_{strategy.key}_on_{code}"
            _seed(on_key, code not in state["off"])
            if not st.toggle("Include this stock", key=on_key):
                off.add(code)
            table = group[list(columns)].rename(columns=columns)
            table.insert(0, "Use", ~group["trade_id"].isin(state["unticked"]).to_numpy())
            edited = st.data_editor(
                table, key=f"bt_{strategy.key}_ed_{code}_{tag}", hide_index=True, width="stretch",
                disabled=list(table.columns[1:]),
                column_config={"Use": st.column_config.CheckboxColumn(help="Untick to leave this trade out"),
                               "Entry price": st.column_config.NumberColumn(format="%.3f"),
                               "Exit price": st.column_config.NumberColumn(format="%.3f"),
                               "Net profit ($)": st.column_config.NumberColumn(format="dollar")},
            )
            unticked |= set(group["trade_id"][~edited["Use"].to_numpy(dtype=bool)])
    # Stocks outside the chosen industry have no panel here; keep what was switched off or unticked there
    state["off"] = off | (state["off"] - set(shown["asx_code"]))
    state["unticked"] = unticked | (state["unticked"] - set(shown["trade_id"]))


def backtest_summary(strategy, trades: pd.DataFrame, holdings: pd.DataFrame, counted: pd.Series,
                     amount: float, cost: float):
    figures = summarise(trades, holdings, counted, amount, cost)
    row1, row2 = st.columns(5), st.columns(5)
    row1[0].metric("Net profit", _show(figures["net"], "dollar"))
    row1[1].metric("Trades", figures["trades"])
    row1[2].metric("Win rate", _show(figures["win_rate"], "percent"))
    row1[3].metric("Average return per trade", _show(figures["avg_return"], "percent"))
    row1[4].metric("Total return", _show(figures["total_return"], "percent"))
    row2[0].metric("Max drawdown", _show(figures["max_drawdown"], "dollar"))
    row2[1].metric("Time in market", _show(figures["time_in_market"], "percent"))
    row2[2].metric("Buy-and-hold net profit", _show(figures["hold_net"], "dollar"))
    row2[3].metric("Buy-and-hold average return", _show(figures["hold_return"], "percent"))
    for column, heading in strategy.splits:
        st.markdown(f"**By {heading.lower()}**")
        labels = {"value": heading, **FIGURES}
        st.dataframe(split_table(trades, holdings, counted, amount, cost, column).rename(columns=labels),
                     hide_index=True, width="stretch", key=f"bt_{strategy.key}_split_{column}",
                     column_config=_figure_config(FIGURES))


PERFORMER_COLUMNS = {"asx_code": "Code", "company_name": "Company", "trades": "Trades", "net": "Net profit ($)",
                     "win_rate": "Win rate", "avg_return": "Average return per trade"}


def top_and_worst(trades: pd.DataFrame, counted: pd.Series, amount: float, cost: float, key: str):
    """The best and worst stocks by net profit over their counted trades, in a collapsed panel."""
    with st.expander("Top and worst performers", expanded=False):
        n = st.slider("Stocks in each list", min_value=1, max_value=20, value=5, key="bt_top_n")
        table = stock_table(trades, counted, amount, cost)
        if table.empty:
            st.info("No trades count with these settings.")
            return
        st.caption(f"Each stock's net profit over its counted trades, so the lists follow the switches, ticks, "
                   f"filters and exits above. {len(table)} stocks have counted trades"
                   + ("; with fewer than twice the list length, a stock can appear in both." if len(table) < 2 * n
                      else "."))
        table = table.assign(company_name=table["asx_code"].map(load_names()))[list(PERFORMER_COLUMNS)]
        config = {"Net profit ($)": st.column_config.NumberColumn(format="dollar"),
                  "Win rate": st.column_config.NumberColumn(format="percent"),
                  "Average return per trade": st.column_config.NumberColumn(format="percent")}
        best, worst = st.columns(2)
        best.markdown(f"**Top {n}**")
        best.dataframe(table.head(n).rename(columns=PERFORMER_COLUMNS), hide_index=True, width="stretch",
                       key=f"{key}_top", column_config=config)
        worst.markdown(f"**Worst {n}**")
        lowest = table.sort_values(["net", "asx_code"]).head(n)   # worst first; ties in code order
        worst.dataframe(lowest.rename(columns=PERFORMER_COLUMNS), hide_index=True,
                        width="stretch", key=f"{key}_worst", column_config=config)


def days_held_histogram(trades: pd.DataFrame, counted: pd.Series, amount: float, cost: float, key: str):
    """Days held by winning and losing trades side by side, with the win rate in each bin."""
    t = trades[counted]
    if t.empty:
        st.info("No trades count with these settings.")
        return
    step = days_held_step(t["days_held"].max())
    net = pd.Series(net_profit(t["entry_price"], t["exit_price"], amount, cost), index=t.index)
    fig = go.Figure()
    for name, mask, color in (("Winners", net > 0, "#2e7d32"), ("Losers", net <= 0, "#c62828")):
        days = t.loc[mask, "days_held"]
        fig.add_trace(go.Histogram(
            x=days, name=f"{name} ({len(days)}, median {days.median():.0f} days)" if len(days) else name,
            xbins={"start": 0, "end": int(-(-t["days_held"].max() // step) * step), "size": step},
            marker_color=color, opacity=0.65,
            hovertemplate="%{x} days: %{y} trades<extra>" + name + "</extra>"))
    fig.update_layout(barmode="overlay", height=340, margin={"l": 40, "r": 10, "t": 10, "b": 40},
                      xaxis_title="Trading days held", yaxis_title="Trades", legend={"orientation": "h", "y": 1.12})
    st.plotly_chart(fig, width="stretch", key=f"{key}_chart")
    table = days_held_table(trades, counted, amount, cost, step)
    table.insert(0, "Days held", [f"{lo + 1} to {hi}" for lo, hi in zip(table["low"], table["high"])])
    table = table.drop(columns=["low", "high"]).rename(columns={
        "trades": "Trades", "winners": "Winners", "losers": "Losers", "win_rate": "Win rate",
        "avg_return": "Average return per trade"})
    st.dataframe(table, hide_index=True, width="stretch", key=f"{key}_table",
                 column_config={"Win rate": st.column_config.NumberColumn(format="percent"),
                                "Average return per trade": st.column_config.NumberColumn(format="percent")})


@st.fragment
def strategy_backtest(ranges: pd.DataFrame, industry: set[str] | None = None):
    """Every registered strategy, compared, with one opened for its settings, trades and chart.

    Runs as a fragment, so a tick or switch reruns only this tab.
    """
    st.caption("Simulated from the downloaded prices and the current results. Every trade invests the same "
               "amount, with no compounding, and pays the cost on the buy and on the sell.")
    c1, c2, _ = st.columns([2, 2, 3])
    amount = c1.number_input("Amount per trade ($)", min_value=100, max_value=10_000_000, value=BACKTEST_AMOUNT,
                             step=1000, key="bt_amount")
    cost = c2.number_input("Cost per side (%)", min_value=0.0, max_value=5.0, value=BACKTEST_COST, step=0.05,
                           key="bt_cost", help="Brokerage plus spread and slippage, on each buy and each sell.") / 100
    st.subheader("Comparison")
    st.caption("Each row uses that strategy's ticked trades and switched-on stocks.")
    comparison = st.container()

    key = st.radio("Strategy", list(REGISTRY), format_func=lambda k: REGISTRY[k].name, horizontal=True,
                   key="bt_strategy")
    strategy = REGISTRY[key]
    state = _strategy_state(strategy)
    st.caption(strategy.description)
    strategy_settings(strategy, state)
    signature = _signature(strategy, state["params"])
    if state["ticks_for"] != signature:
        state["unticked"], state["ticks_for"] = set(), signature
    trades, holdings = load_trades(key, signature, str(PRICES_DIR), str(RESULTS_DIR), _backtest_stamps())
    trades = in_codes(trades, industry)
    trades = trades.sort_values(["asx_code", "entry_date", "group"], kind="stable")   # each stock's trades in date order
    summary_area = st.container()   # filled after the panels are read, so it shows their ticks
    performers_area = st.container()

    st.subheader("Trades by stock")
    st.caption(f"{trades['asx_code'].nunique()} stocks, {len(trades)} trades. Switch a stock off or untick a trade "
               "to leave it out of every figure and the comparison table. Trades outside the ticked filters stay "
               "listed but do not count.")
    stock_panels(strategy, trades, state, amount, cost)

    with summary_area:
        backtest_summary(strategy, trades, holdings, _counted(strategy, trades, state), amount, cost)
    with performers_area:
        top_and_worst(trades, _counted(strategy, trades, state), amount, cost, f"bt_{key}_performers")
    rows = []
    for s in REGISTRY.values():
        s_state = _strategy_state(s)
        s_trades, s_holdings = load_trades(s.key, _signature(s, s_state["params"]), str(PRICES_DIR),
                                           str(RESULTS_DIR), _backtest_stamps())
        s_trades = in_codes(s_trades, industry)
        figures = summarise(s_trades, s_holdings, _counted(s, s_trades, s_state), amount, cost)
        rows.append({"Strategy": s.name, **{FIGURES[k]: v for k, v in figures.items()}})
    comparison.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", key="bt_comparison",
                         column_config=_figure_config(FIGURES))

    st.subheader("Days held: winners and losers")
    st.caption("A winner has net profit above zero. Trades still open count at their last close, so their days "
               "held are cut short. How long a trade lasted is only known once it ends, so this describes the "
               "exit rule's results rather than a signal available at entry.")
    days_held_histogram(trades, _counted(strategy, trades, state), amount, cost, f"bt_{key}_days")

    st.subheader("Chart")
    codes = sorted(trades["asx_code"].unique())
    if not codes:
        st.info("No trades with these settings.")
        return
    if st.session_state.get(f"bt_{key}_stock") not in codes:
        st.session_state[f"bt_{key}_stock"] = codes[0]
    names = load_names()
    code = st.selectbox("Stock", codes, format_func=lambda c: f"{c} - {names.get(c, '')}", key=f"bt_{key}_stock")
    stock_chart(code, ranges[ranges["asx_code"] == code], prefix="bt_", table_columns=["horizon", *RANGE_TABLE_COLUMNS],
                trades=trades[trades["asx_code"] == code])


@st.cache_data(show_spinner=False)
def load_latest_price_date(prices_dir: str, stamp: float) -> str | None:
    return download.latest_price_date(prices_dir)


def price_job() -> tuple[download.Job | None, bool]:
    """The current or last download/analysis job, and whether it is still running.

    The job runs in its own thread, so clicks and reruns on the page cannot interrupt it.
    When it has finished well, the caches are cleared once so every tab reads the new files.
    """
    job = download.current_job()
    # After any finished job, so nothing cached while prices were being swapped (or put back) survives
    if job is not None and job.done and not job.caches_cleared:
        job.caches_cleared = True
        st.cache_data.clear()
    return job, job is not None and not job.done


def price_job_running() -> bool:
    job = download.current_job()
    return job is not None and not job.done


def start_price_job(kind: str):
    """Start a background job and remember that this browser session started it.

    On a friend's self-updating copy, Update prices first checks the access key; a refused key
    locks the app (the rerun then shows only the error).
    """
    if kind == "update" and selfupdate.managed(PROJECT_ROOT):
        with st.spinner("Connecting..."):
            refused = selfupdate.check_access(PROJECT_ROOT) == "refused"
        if refused:
            st.rerun()
    job = download.start(kind, PRICES_DIR, RESULTS_DIR)
    st.session_state.setdefault("price_jobs", set()).add(job.id)
    st.rerun()


@st.fragment(run_every=1.0)
def price_job_progress(note: str):
    """Progress of the running job, refreshed every second; reruns the page when it finishes."""
    job = download.current_job()
    if job is None:
        return
    if job.done:
        st.rerun()
    st.progress(job.share, text=f"{job.text}. {note}")


def show_job_outcome(job: download.Job | None):
    """The result of the last job this browser session started; it stays until the next one."""
    if job is not None and job.done and job.id in st.session_state.get("price_jobs", ()):
        (st.success if job.outcome.ok else st.error)(job.outcome.message)


def first_run(job: download.Job | None, running: bool):
    """No results yet: offer to download prices, or to analyse prices that are already here."""
    if running:
        price_job_progress("This page shows the tabs when it is done.")
        return
    show_job_outcome(job)
    if any(PRICES_DIR.glob("*.csv")):
        st.info("Prices are here but have not been analysed yet.")
        if st.button("Analyse prices", key="download_prices", type="primary"):
            start_price_job("analyse")
    else:
        st.info("No prices yet. Download prices fetches five years of daily prices for every stock in the "
                "ASX 300 list from Yahoo Finance and then analyses them. It takes about two minutes.")
        if st.button("Download prices", key="download_prices", type="primary"):
            start_price_job("update")


def price_bar(job: download.Job | None, running: bool):
    """The latest price date and the Update prices button, above the tabs."""
    if running:
        price_job_progress("You can keep using the tabs; this page refreshes when it is done.")
    else:
        show_job_outcome(job)
    left, right = st.columns([5, 1])
    left.caption(f"Prices up to {load_latest_price_date(str(PRICES_DIR), _prices_stamp()) or 'unknown'}")
    if right.button("Update prices", key="update_prices", disabled=running,
                    help="Download the latest prices from Yahoo Finance and analyse them again (about two minutes)"):
        start_price_job("update")


def main():
    st.set_page_config(page_title="Stock Scanner", layout="wide")
    if selfupdate.locked_for_app(PROJECT_ROOT):   # a friend's copy whose access was removed or switched off
        st.error(selfupdate.LOCKED_MESSAGE)
        st.stop()
    st.title("Stock Scanner")
    job, running = price_job()
    summary_path = RESULTS_DIR / "run_summary.json"
    if not summary_path.exists():
        first_run(job, running)
        return
    price_bar(job, running)
    ranges, scores, summary = load_results(str(RESULTS_DIR), _stamp(summary_path))
    industry = industry_picker()
    screener_tab, watchlist_tab, backtest_tab = st.tabs(["Research screener", "Live watchlist", "Strategy backtest"])
    with screener_tab:
        screener(ranges, scores, summary, industry)
    with watchlist_tab:
        live_watchlist(ranges, scores, industry)
    with backtest_tab:
        strategy_backtest(ranges, industry)


main()
