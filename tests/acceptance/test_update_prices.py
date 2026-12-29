"""C-003: Download prices and Update prices through the app, offline.

The app runs against temporary data folders (RANGESCAN_PRICES_DIR, RANGESCAN_RESULTS_DIR).
A fake fetch_batch serves the cached price files, optionally with one extra trading day
after their last date, so nothing touches the network.
"""

import hashlib
import shutil
import socket
import sys
import threading
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from rangescan import data, download

APP = str(Path(__file__).resolve().parents[2] / "app" / "streamlit_app.py")
TABS = ["Research screener", "Live watchlist", "Strategy backtest"]
CACHED_LAST = download.latest_price_date(data.DEFAULT_PRICES_DIR)
NEW_DAY = (pd.Timestamp(CACHED_LAST) + pd.offsets.BDay(1)).strftime("%Y-%m-%d")


def _cached(symbol: str) -> pd.DataFrame | None:
    path = data.price_path(data.DEFAULT_PRICES_DIR, symbol.removesuffix(".AX"))
    return pd.read_csv(path, index_col="Date", parse_dates=True) if path.exists() else None


class CachedYahoo:
    """fetch_batch stand-in: the cached files, plus optional extra rows, minus failed symbols."""

    def __init__(self, extra: dict | None = None, fail=()):
        self.extra, self.fail = extra or {}, set(fail)

    def __call__(self, symbols, cache):
        out = {}
        for s in symbols:
            frame = None if s in self.fail else _cached(s)
            if frame is not None:
                if s in self.extra:
                    frame = pd.concat([frame, self.extra[s]])
                out[s] = frame
        return out


def _new_day(frame: pd.DataFrame, high: float | None = None) -> pd.DataFrame:
    """One more trading day: flat at the last close, or rising to `high`."""
    last = frame.iloc[-1]
    close = high if high is not None else last["Close"]
    row = {"Open": last["Close"], "High": max(close, last["Close"]), "Low": last["Close"], "Close": close,
           "Adj Close": close, "Volume": last["Volume"], "Dividends": 0.0, "Stock Splits": 0.0}
    return pd.DataFrame([row], index=pd.DatetimeIndex([NEW_DAY], name="Date"))


def _near_high_code() -> tuple[str, float]:
    """The trading stock closest to its 52-week high, and a new high 3% above it.

    Suspended stocks (zero-volume bars, such as SDF at the end of 2026) are skipped:
    zero-volume days count as non-trading days, so their new high would be ignored.
    """
    best = None
    for code in data.load_universe()["asx_code"]:
        frame = _cached(f"{code}.AX")
        if (frame is None or len(frame) < 260 or frame.index[-1].strftime("%Y-%m-%d") != CACHED_LAST
                or (frame["Volume"].iloc[-5:] <= 0).any()):
            continue
        ratio = frame["High"].iloc[-250:].max() / frame["Close"].iloc[-1]
        if best is None or ratio < best[1]:
            best = (code, ratio, frame["High"].iloc[-250:].max())
    return best[0], round(best[2] * 1.03, 4)


def _hashes(folder: Path) -> dict:
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def _blocked(*args, **kwargs):
    raise AssertionError("a test tried to use the network")


@pytest.fixture()
def folders(tmp_path, monkeypatch):
    """Empty data folders for the app, no leftover job, and no network."""
    prices, results = tmp_path / "data" / "prices" / "daily", tmp_path / "results"
    monkeypatch.setenv("RANGESCAN_PRICES_DIR", str(prices))
    monkeypatch.setenv("RANGESCAN_RESULTS_DIR", str(results))
    monkeypatch.setattr(download, "RETRY_PAUSE", 0)
    monkeypatch.setattr(download, "_job", None)
    monkeypatch.setitem(sys.modules, "yfinance", None)   # the real fetcher can never reach Yahoo
    monkeypatch.setattr(socket.socket, "connect", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)
    yield prices, results
    job = download.current_job()
    if job is not None and job.thread is not None:
        job.thread.join(300)


@pytest.fixture(scope="module")
def analysed(tmp_path_factory):
    """Prices and results from one offline download and scan, copied into each test that needs them."""
    root = tmp_path_factory.mktemp("analysed")
    prices, results = root / "prices" / "daily", root / "results"
    real = download.fetch_batch
    download.fetch_batch = CachedYahoo()
    try:
        outcome = download.update(prices, results)
    finally:
        download.fetch_batch = real
    assert outcome.ok, outcome.message
    return prices, results


def _copy_in(source, folders):
    for src, dst in zip(source, folders):
        shutil.copytree(src, dst)


def _run(target):
    """Run an AppTest, or the AppTest behind a clicked widget, and check nothing raised."""
    at = target.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def _finish(at):
    """Wait for the background job a click started, then rerun the page as its polling would."""
    job = download.current_job()
    assert job is not None
    job.thread.join(300)
    assert job.done
    return _run(at)


def _caption(at) -> str:
    return next(c.value for c in at.caption if c.value.startswith("Prices up to"))


def test_first_run_downloads_then_update_brings_in_a_new_day(folders, monkeypatch):
    prices, results = folders
    monkeypatch.setattr(download, "fetch_batch", CachedYahoo())
    at = _run(AppTest.from_file(APP, default_timeout=300))
    assert len(at.tabs) == 0
    [button] = at.button
    assert (button.key, button.label) == ("download_prices", "Download prices")
    assert "No prices yet" in at.info[0].value

    _finish(_run(at.button(key="download_prices").click()))
    assert [t.label for t in at.tabs] == TABS
    expected = len(list(data.DEFAULT_PRICES_DIR.glob("*.csv")))
    assert at.success[0].value.startswith(f"Downloaded {expected} of 330 stocks, up to {CACHED_LAST}.")
    assert _caption(at) == f"Prices up to {CACHED_LAST}"
    assert (results / "run_summary.json").exists() and len(list(prices.glob("*.csv"))) == expected

    code, high = _near_high_code()
    extra = {f"{c}.AX": _new_day(_cached(f"{c}.AX")) for c in data.load_universe()["asx_code"]
             if _cached(f"{c}.AX") is not None}
    extra[f"{code}.AX"] = _new_day(_cached(f"{code}.AX"), high=high)
    monkeypatch.setattr(download, "fetch_batch", CachedYahoo(extra))
    _finish(_run(at.button(key="update_prices").click()))
    assert _caption(at) == f"Prices up to {NEW_DAY}"
    assert f"up to {NEW_DAY}" in at.success[0].value
    # Screener: the new high is the stock's 52-week high
    table = at.dataframe[0].value.set_index("Code")
    assert table.loc[code, "52-week high"] == pytest.approx(high)
    # Watchlist: dated by the new day
    assert [s.value for s in at.tabs[1].subheader][0] == f"Prices as of {NEW_DAY}"
    # Backtest: trend positions still open are valued on the new day (suspended stocks keep
    # their last trading day, because zero-volume days are not trading days)
    editors = [d.value for d in at.tabs[2].dataframe if d.key and d.key.startswith("bt_trend_ed_")]
    open_exits = {str(v)[:10] for e in editors for v in e.loc[e["Exit reason"] == "Still open", "Exit date"]}
    assert NEW_DAY in open_exits and max(open_exits) == NEW_DAY
    assert download.previous_dir(prices).exists()


def test_while_an_update_runs_the_tabs_stay_usable_and_a_second_press_does_nothing(folders, analysed, monkeypatch):
    prices, results = folders
    _copy_in(analysed, folders)
    release, calls = threading.Event(), []
    serve = CachedYahoo()

    def slow(symbols, cache):
        calls.append(symbols)
        release.wait(60)
        return serve(symbols, cache)

    monkeypatch.setattr(download, "fetch_batch", slow)
    try:
        at = _run(_run(AppTest.from_file(APP, default_timeout=300)).button(key="update_prices").click())
        job = download.current_job()
        assert not job.done
        [bar] = at.get("progress")
        assert "this page refreshes when it is done" in bar.text
        assert at.button(key="update_prices").disabled
        assert at.button(key="rerun").disabled                         # the screener cannot rescan meanwhile
        assert [t.label for t in at.tabs] == TABS                      # old data still on screen
        _run(at.radio(key="bt_strategy").set_value("zone"))            # clicking around does not stop it
        assert download.current_job() is job and not job.done
        assert download.start("update", prices, results) is job        # a second press does nothing
    finally:
        release.set()
    _finish(at)
    batches = [c for c in calls if len(c) > 1]
    assert job.outcome.ok and len(batches) == 7                        # 330 stocks in batches of 50, once
    assert len(calls) - len(batches) == len(job.outcome.failed)        # then one retry per stock with no data
    assert not job.thread.daemon                                       # quitting the app lets an update finish
    assert not at.get("progress") and not at.button(key="update_prices").disabled
    assert at.success[0].value.startswith("Downloaded")
    other = _run(AppTest.from_file(APP, default_timeout=300))           # another browser window
    assert not other.success and not other.button(key="update_prices").disabled


def test_analyse_prices_when_prices_exist_without_results(folders, analysed, monkeypatch):
    prices, results = folders
    shutil.copytree(analysed[0], prices)
    monkeypatch.setattr(download, "fetch_batch", _blocked)            # Analyse prices must not download
    at = _run(AppTest.from_file(APP, default_timeout=300))
    [button] = at.button
    assert (button.key, button.label) == ("download_prices", "Analyse prices")
    _finish(_run(at.button(key="download_prices").click()))
    assert [t.label for t in at.tabs] == TABS
    assert (results / "run_summary.json").exists()
    assert download.current_job().outcome.message == "Analysed the prices."


def test_a_failed_update_keeps_the_previous_data_on_screen(folders, analysed, monkeypatch):
    prices, results = folders
    _copy_in(analysed, folders)
    before = _hashes(prices.parent), _hashes(results)
    codes = sorted(p.stem for p in prices.glob("*.csv"))
    monkeypatch.setattr(download, "fetch_batch", CachedYahoo(fail={f"{c}.AX" for c in codes[:40]}))
    at = _run(AppTest.from_file(APP, default_timeout=300))
    _finish(_run(at.button(key="update_prices").click()))
    succeeded = len(codes) - 40
    assert f"Only {succeeded} of 330 stocks downloaded ({330 - succeeded} failed)" in at.error[0].value
    assert [t.label for t in at.tabs] == TABS
    assert _caption(at) == f"Prices up to {CACHED_LAST}"
    assert (_hashes(prices.parent), _hashes(results)) == before


def test_without_yfinance_both_buttons_explain_and_change_nothing(folders, analysed, monkeypatch):
    prices, results = folders
    monkeypatch.setitem(sys.modules, "yfinance", None)               # the real fetch_batch cannot import it
    at = _run(AppTest.from_file(APP, default_timeout=300))
    _finish(_run(at.button(key="download_prices").click()))
    assert "yfinance library is not installed" in at.error[0].value
    assert not prices.parent.exists() and not results.exists()

    _copy_in(analysed, folders)
    before = _hashes(prices.parent), _hashes(results)
    at = _run(AppTest.from_file(APP, default_timeout=300))
    _finish(_run(at.button(key="update_prices").click()))
    assert "yfinance library is not installed" in at.error[0].value
    assert [t.label for t in at.tabs] == TABS
    assert (_hashes(prices.parent), _hashes(results)) == before
