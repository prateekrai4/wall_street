"""C-001, C-002: the price downloader and the update sequence, offline, with a fake fetcher.

No test touches the network: fetch_batch is replaced, or yfinance's import is blocked.
"""

import hashlib
import json
import socket
import sys
import threading
import types
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from rangescan import data, download, pipeline
from rangescan.settings import load_defaults

CODES = [f"T{i:02d}" for i in range(10)]
LAST_DAY = "2026-12-24"


def _raw(code: str, days: int = 30, last: str = LAST_DAY) -> pd.DataFrame:
    """A yfinance-shaped frame: DatetimeIndex named Date, Yahoo's columns plus one it adds for funds."""
    dates = pd.bdate_range(end=last, periods=days, name="Date")
    rng = np.random.default_rng(sum(map(ord, code)))
    close = 10 + np.cumsum(rng.normal(0, 0.1, days))
    return pd.DataFrame({
        "Open": close - 0.05, "High": close + 0.2, "Low": close - 0.2, "Close": close, "Adj Close": close * 0.9,
        "Volume": rng.integers(1_000, 9_000, days), "Dividends": 0.0, "Stock Splits": 0.0, "Capital Gains": 0.0,
    }, index=dates)


class FakeYahoo:
    """Stands in for fetch_batch: serves frames, records every call, can fail stocks."""

    def __init__(self, frames: dict, fail_always=(), fail_in_batch=(), raise_on=None):
        self.frames, self.fail_always, self.fail_in_batch, self.raise_on = frames, set(fail_always), \
            set(fail_in_batch), raise_on
        self.calls: list[tuple[list[str], Path]] = []

    def __call__(self, symbols, cache):
        self.calls.append((list(symbols), cache))
        if self.raise_on is not None and self.raise_on in symbols:
            return {s: pd.DataFrame({"Close": [1.0]}, index=["not a date"]) for s in symbols}
        out = {}
        for s in symbols:
            if s in self.fail_always or (len(symbols) > 1 and s in self.fail_in_batch):
                continue
            out[s] = self.frames[s]
        return out


@pytest.fixture()
def universe(tmp_path) -> Path:
    path = tmp_path / "universe.csv"
    pd.DataFrame({"asx_code": CODES, "yahoo_symbol": [f"{c}.AX" for c in CODES],
                  "company_name": [f"Company {c}" for c in CODES]}).to_csv(path, index=False)
    return path


@pytest.fixture()
def folders(tmp_path):
    return tmp_path / "data" / "prices" / "daily", tmp_path / "results"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """No pauses, no leftover job, and no way to reach Yahoo.

    yfinance's import is blocked (it sends requests through curl_cffi, which socket patches do
    not catch), so a test that reached the real fetch_batch gets MissingLibrary, not the network.
    """
    monkeypatch.setattr(download, "RETRY_PAUSE", 0)
    monkeypatch.setattr(download, "RENAME_WAIT", 0)
    monkeypatch.setattr(download, "_job", None)
    monkeypatch.setitem(sys.modules, "yfinance", None)

    def blocked(*args, **kwargs):
        raise AssertionError("a test tried to use the network")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)


def _fake(monkeypatch, **kwargs) -> FakeYahoo:
    fake = FakeYahoo({f"{c}.AX": _raw(c) for c in CODES}, **kwargs)
    monkeypatch.setattr(download, "fetch_batch", fake)
    return fake


def _hashes(folder: Path) -> dict:
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def _seed_prices(prices: Path, last="2026-11-30"):
    prices.mkdir(parents=True)
    for c in CODES:
        download.to_file_frame(_raw(c, last=last)).to_csv(prices / f"{c}.csv", lineterminator="\n")


def test_written_files_load_with_the_fetched_values(monkeypatch, universe, folders):
    prices, _ = folders
    _fake(monkeypatch)
    outcome = download.download(prices, universe)
    assert outcome.ok and (outcome.requested, outcome.succeeded, outcome.failed) == (10, 10, [])
    assert outcome.latest_date == LAST_DAY
    for c in CODES:
        loaded = data.load_prices(prices, c)
        raw = _raw(c)
        assert list(loaded["date"].dt.strftime("%Y-%m-%d")) == list(raw.index.strftime("%Y-%m-%d"))
        np.testing.assert_allclose(loaded["close"], raw["Close"].round(data.PRICE_DECIMALS))
        np.testing.assert_allclose(loaded["open"], raw["Open"].round(data.PRICE_DECIMALS))
        assert list(loaded["volume"]) == list(raw["Volume"])
    header = (prices / "T00.csv").read_text().splitlines()[0]
    assert header == "Date," + ",".join(download.FILE_COLUMNS)   # the cached layout, without extra columns
    report = json.loads((prices / download.REPORT_NAME).read_text())
    assert (report["requested"], report["succeeded"], report["failed"], report["latest_date"]) == (10, 10, [], LAST_DAY)
    assert download.latest_price_date(prices) == LAST_DAY


def test_empty_rows_are_dropped_unless_a_dividend_or_split_falls_on_them():
    raw = _raw("T00", days=5)
    days = raw.index
    raw.loc[days[1], download.PRICE_FIELDS] = np.nan                 # no prices, no action
    raw.loc[days[2], download.PRICE_FIELDS] = np.nan
    raw.loc[days[2], "Dividends"] = 0.25                             # no prices, but a dividend
    raw.loc[days[3], download.PRICE_FIELDS] = np.nan
    raw.loc[days[3], "Stock Splits"] = 0.2                           # no prices, but a consolidation
    frame = download.to_file_frame(raw)
    kept = [d.strftime("%Y-%m-%d") for d in (days[0], days[2], days[3], days[4])]
    assert list(frame.index) == kept
    assert frame.loc[kept[1], "Dividends"] == 0.25


def test_stocks_are_fetched_in_batches(monkeypatch, universe, folders):
    prices, _ = folders
    monkeypatch.setattr(download, "BATCH_SIZE", 3)
    fake = _fake(monkeypatch)
    download.download(prices, universe)
    assert [len(symbols) for symbols, _ in fake.calls] == [3, 3, 3, 1]


def test_retries_stop_once_90_percent_cannot_be_reached(monkeypatch, universe, folders):
    prices, _ = folders
    fake = _fake(monkeypatch, fail_always={"T01.AX", "T02.AX", "T03.AX"})   # 7 arrive; 9 are needed
    outcome = download.download(prices, universe)
    singles = [symbols for symbols, _ in fake.calls if len(symbols) == 1]
    assert singles == [["T01.AX"], ["T02.AX"]]          # after two misses, 7 + 1 can no longer reach 9
    assert not outcome.ok and outcome.failed == ["T01", "T02", "T03"]


def test_fetch_batch_reads_the_frames_yfinance_returns(monkeypatch, tmp_path):
    """The real fetch_batch against a stand-in yfinance module (no network)."""
    seen = {}

    def multi(symbols):
        good = _raw("T00", days=4)
        failed = pd.DataFrame(np.nan, index=good.index, columns=good.columns)   # yfinance's frame for a failed ticker
        parts = {"T00.AX": good, "T01.AX": failed}
        return pd.concat({s: parts[s] for s in symbols}, axis=1)

    def fake_download(symbols, **kwargs):
        seen.update(kwargs)
        return multi(symbols) if len(symbols) > 1 else _raw("T00", days=4)

    fake = types.SimpleNamespace(download=fake_download, set_tz_cache_location=lambda path: seen.update(cache=path))
    monkeypatch.setitem(sys.modules, "yfinance", fake)
    got = download.fetch_batch(["T00.AX", "T01.AX"], tmp_path / "cache")
    assert set(got) == {"T00.AX", "T01.AX"}
    assert not download.to_file_frame(got["T00.AX"]).empty and download.to_file_frame(got["T01.AX"]).empty
    assert (seen["period"], seen["interval"], seen["auto_adjust"], seen["actions"]) == ("5y", "1d", False, True)
    assert seen["cache"] == str(tmp_path / "cache")
    single = download.fetch_batch(["T00.AX"], tmp_path / "cache")      # one symbol, single-level columns
    assert list(single) == ["T00.AX"] and len(download.to_file_frame(single["T00.AX"])) == 4
    fake.download = lambda symbols, **kwargs: pd.DataFrame()
    assert download.fetch_batch(["T00.AX", "T01.AX"], tmp_path / "cache") == {}


def test_failed_stocks_are_retried_once_each_on_their_own(monkeypatch, universe, folders):
    prices, _ = folders
    fake = _fake(monkeypatch, fail_in_batch={"T03.AX"}, fail_always={"T07.AX"})
    outcome = download.download(prices, universe)
    singles = [symbols for symbols, _ in fake.calls if len(symbols) == 1]
    assert sorted(singles) == [["T03.AX"], ["T07.AX"]]               # one retry each, alone
    assert outcome.ok and outcome.succeeded == 9 and outcome.failed == ["T07"]
    assert (prices / "T03.csv").exists() and not (prices / "T07.csv").exists()
    assert json.loads((prices / download.REPORT_NAME).read_text())["failed"] == ["T07"]


def test_enough_stocks_replace_the_prices_and_keep_one_previous_copy(monkeypatch, universe, folders):
    prices, _ = folders
    _seed_prices(prices)
    seeded = _hashes(prices)
    _fake(monkeypatch)
    assert download.download(prices, universe).ok
    previous = download.previous_dir(prices)
    assert _hashes(previous) == seeded
    first = _hashes(prices)
    assert download.download(prices, universe).ok
    assert _hashes(previous) == first                                 # the older copy is gone, not kept too
    siblings = sorted(p.name for p in prices.parent.iterdir())
    assert siblings == ["daily", "daily.previous", "yfinance_cache"] or siblings == ["daily", "daily.previous"]


def test_too_few_stocks_leave_the_prices_exactly_as_they_were(monkeypatch, universe, folders):
    prices, _ = folders
    _seed_prices(prices)
    before = _hashes(prices)
    _fake(monkeypatch, fail_always={"T01.AX", "T02.AX"})              # 8 of 10 = 80%
    outcome = download.download(prices, universe)
    assert not outcome.ok and (outcome.succeeded, outcome.failed) == (8, ["T01", "T02"])
    assert "Only 8 of 10 stocks downloaded (2 failed)" in outcome.message
    assert _hashes(prices) == before
    assert not download.staging_dir(prices).exists() and not download.previous_dir(prices).exists()


def test_an_error_part_way_leaves_the_prices_exactly_as_they_were(monkeypatch, universe, folders):
    prices, results = folders
    _seed_prices(prices)
    before = _hashes(prices)
    monkeypatch.setattr(download, "BATCH_SIZE", 3)
    fake = _fake(monkeypatch, raise_on="T05.AX")                       # the second batch returns junk
    outcome = download.update(prices, results, universe_path=universe)
    assert not outcome.ok and outcome.message.startswith("The download stopped")
    assert len(fake.calls) == 2 and _hashes(prices) == before
    assert not download.staging_dir(prices).exists() and not results.exists()


def test_a_failed_swap_puts_the_prices_back_exactly_as_they_were(monkeypatch, universe, folders):
    prices, results = folders
    _seed_prices(prices)
    before = _hashes(prices)
    _fake(monkeypatch)
    real = download._rename

    def rename(source, target):
        if source == download.staging_dir(prices):
            assert (source / "T00.csv").exists()                       # everything was written first
            raise OSError("disk full")
        real(source, target)

    monkeypatch.setattr(download, "_rename", rename)
    outcome = download.update(prices, results, universe_path=universe)
    assert not outcome.ok and "disk full" in outcome.message
    assert _hashes(prices) == before                                   # moved aside, then moved back
    assert not download.staging_dir(prices).exists() and not download.previous_dir(prices).exists()


def test_renames_wait_for_a_file_windows_is_holding(monkeypatch, tmp_path):
    source, target = tmp_path / "a.partial", tmp_path / "a"
    source.mkdir()
    attempts = []
    real = download.os.replace

    def flaky(src, dst):
        attempts.append(src)
        if len(attempts) < 3:
            raise PermissionError("in use")
        real(src, dst)

    monkeypatch.setattr(download.os, "replace", flaky)
    download._rename(source, target)
    assert len(attempts) == 3 and target.is_dir()
    def always_held(src, dst):
        raise PermissionError("in use")

    monkeypatch.setattr(download.os, "replace", always_held)
    with pytest.raises(PermissionError):
        download._rename(target, source)                               # gives up after RENAME_TRIES


def test_only_universe_symbols_are_sent_and_the_cache_sits_next_to_the_prices(monkeypatch, universe, folders):
    prices, _ = folders
    fake = _fake(monkeypatch, fail_always={"T09.AX"})
    download.download(prices, universe)
    sent = {s for symbols, _ in fake.calls for s in symbols}
    assert sent == {f"{c}.AX" for c in CODES}
    assert {cache for _, cache in fake.calls} == {prices.parent / "yfinance_cache"}
    assert download.cache_dir(prices) == prices.parent / "yfinance_cache"


def test_without_yfinance_nothing_changes(monkeypatch, universe, folders):
    prices, results = folders
    _seed_prices(prices)
    before = _hashes(prices)
    monkeypatch.setitem(sys.modules, "yfinance", None)                # import fails before any network call
    outcome = download.update(prices, results, universe_path=universe)
    assert not outcome.ok and "yfinance library is not installed" in outcome.message
    assert _hashes(prices) == before and not results.exists()
    assert sorted(p.name for p in prices.parent.iterdir()) == ["daily"]


def test_a_second_update_while_one_runs_does_nothing(monkeypatch, universe, folders):
    prices, results = folders
    fake = _fake(monkeypatch)
    assert download._lock.acquire(blocking=False)
    try:
        outcome = download.update(prices, results, universe_path=universe)
        again = download.analyse(prices, results, universe_path=universe)
    finally:
        download._lock.release()
    assert outcome.busy and again.busy and not outcome.ok
    assert fake.calls == [] and not prices.exists() and not results.exists()


# --- C-002: the scan after new prices ---------------------------------------------------------------------

def _fake_scan(monkeypatch, fail=False) -> list:
    """Replace pipeline.run: record the settings, write placeholder outputs, optionally fail part-way."""
    seen = []

    def run(settings, universe_path, prices_dir, out_dir, workers=None):
        seen.append(settings)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "ranges.csv").write_text("new ranges\n")
        if fail:
            raise RuntimeError("scan broke")
        for name in download.RESULT_FILES[1:]:
            (out_dir / name).write_text(json.dumps({"settings": settings.to_dict()}) if name.endswith(".json")
                                        else f"new {name}\n")
        return {}

    monkeypatch.setattr(pipeline, "run", run)
    return seen


def _seed_results(results: Path, swing_strength=7):
    results.mkdir(parents=True)
    settings = {**load_defaults().to_dict(), "swing_strength": swing_strength}
    (results / "run_summary.json").write_text(json.dumps({"settings": settings}))
    for name in download.RESULT_FILES[:-1]:
        (results / name).write_text(f"old {name}\n")
    (results / "calibration").mkdir()
    (results / "calibration" / "chosen_settings.json").write_text("{}")


def test_the_scan_uses_the_recorded_settings_or_the_calibrated_defaults(monkeypatch, universe, folders):
    prices, results = folders
    _fake(monkeypatch)
    seen = _fake_scan(monkeypatch)
    assert download.update(prices, results, universe_path=universe).ok
    assert seen[-1] == load_defaults()                                   # no results yet
    other = results.with_name("other_results")
    _seed_results(other, swing_strength=7)
    download.rescan(prices, other, universe)
    assert seen[-1].swing_strength == 7 and seen[-1] == download.scan_settings(other)


def test_results_are_replaced_only_after_the_scan_completes(monkeypatch, universe, folders):
    prices, results = folders
    _seed_results(results)
    before = _hashes(results)
    _fake_scan(monkeypatch, fail=True)
    with pytest.raises(RuntimeError):
        download.rescan(prices, results, universe)
    assert _hashes(results) == before and not download.staging_dir(results).exists()
    _fake_scan(monkeypatch)
    download.rescan(prices, results, universe)
    assert (results / "ranges.csv").read_text() == "new ranges\n"
    assert (results / "calibration" / "chosen_settings.json").read_text() == "{}"   # untouched


def test_a_failure_while_replacing_results_rolls_every_file_back(monkeypatch, universe, folders):
    prices, results = folders
    _seed_prices(prices)
    _seed_results(results)
    prices_before, results_before = _hashes(prices), _hashes(results)
    _fake(monkeypatch)
    _fake_scan(monkeypatch)
    real = download._rename

    def rename(source, target):
        if source.name == "scores.csv" and source.parent.name.endswith(".partial"):
            raise PermissionError("scores.csv is open in Excel")      # ranges.csv was already replaced
        real(source, target)

    monkeypatch.setattr(download, "_rename", rename)
    monkeypatch.setattr(download, "RENAME_TRIES", 1)
    outcome = download.update(prices, results, universe_path=universe)
    assert not outcome.ok and "open in Excel" in outcome.message and "put back" in outcome.message
    assert _hashes(results) == results_before and _hashes(prices) == prices_before
    assert not download.previous_dir(results).exists() and not download.staging_dir(results).exists()


def test_a_cleanup_hiccup_after_success_is_not_a_failure(monkeypatch, universe, folders):
    prices, results = folders
    _seed_results(results)
    _fake(monkeypatch)
    _fake_scan(monkeypatch)
    real = download._remove

    def held(folder):
        if folder.exists() and folder.name.startswith("results"):
            raise PermissionError("held by OneDrive")
        real(folder)

    monkeypatch.setattr(download, "_remove", held)
    outcome = download.update(prices, results, universe_path=universe)
    assert outcome.ok, outcome.message
    assert (results / "ranges.csv").read_text() == "new ranges\n" and download.previous_dir(prices).exists() is False


def test_old_results_left_by_a_failed_rollback_are_never_overwritten(monkeypatch, universe, folders):
    prices, results = folders
    _seed_results(results)
    backup = download.previous_dir(results)
    backup.mkdir()
    (backup / "ranges.csv").write_text("rescued\n")
    _fake_scan(monkeypatch)
    with pytest.raises(RuntimeError, match="still in"):
        download.rescan(prices, results, universe)
    assert (backup / "ranges.csv").read_text() == "rescued\n"
    assert (results / "ranges.csv").read_text() == "old ranges.csv\n"


def test_a_failing_scan_puts_the_previous_prices_back(monkeypatch, universe, folders):
    prices, results = folders
    _seed_prices(prices)
    _seed_results(results)
    prices_before, results_before = _hashes(prices), _hashes(results)
    _fake(monkeypatch)
    _fake_scan(monkeypatch, fail=True)
    outcome = download.update(prices, results, universe_path=universe)
    assert not outcome.ok and "the previous prices were put back" in outcome.message
    assert _hashes(prices) == prices_before and _hashes(results) == results_before
    assert not download.previous_dir(prices).exists() and not download.staging_dir(prices).exists()


def test_a_background_job_runs_once_at_a_time_and_always_reports(monkeypatch, universe, folders):
    prices, results = folders
    release = threading.Event()
    fake = _fake(monkeypatch)

    def slow(symbols, cache):
        release.wait(10)
        return fake(symbols, cache)

    monkeypatch.setattr(download, "fetch_batch", slow)
    _fake_scan(monkeypatch)
    job = download.start("update", prices, results, universe_path=universe)
    assert not job.done and download.current_job() is job
    assert download.start("update", prices, results, universe_path=universe) is job   # a second press does nothing
    assert download.start("analyse", prices, results, universe_path=universe) is job
    release.set()
    job.thread.join(10)
    assert job.done and job.outcome.ok and job.share == 1.0
    assert (results / "ranges.csv").read_text() == "new ranges\n"

    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt()

    monkeypatch.setitem(download.JOBS, "update", interrupted)
    broken = download.start("update", prices, results, universe_path=universe)
    assert broken is not job
    broken.thread.join(10)
    assert broken.done and not broken.outcome.ok and "stopped unexpectedly" in broken.outcome.message


def test_update_runs_the_real_scan_on_downloaded_prices(monkeypatch, tmp_path):
    """Three real cached stocks through the real pipeline: results appear with the calibrated defaults."""
    codes = ["BHP", "CBA", "WES"]
    universe = tmp_path / "universe.csv"
    pd.DataFrame({"asx_code": codes, "yahoo_symbol": [f"{c}.AX" for c in codes]}).to_csv(universe, index=False)
    cached = {f"{c}.AX": pd.read_csv(data.price_path(data.DEFAULT_PRICES_DIR, c), index_col="Date", parse_dates=True)
              for c in codes}
    monkeypatch.setattr(download, "fetch_batch", FakeYahoo(cached))
    prices, results = tmp_path / "prices" / "daily", tmp_path / "results"
    outcome = download.update(prices, results, universe_path=universe)
    assert outcome.ok, outcome.message
    summary = json.loads((results / "run_summary.json").read_text())
    assert summary["universe_size"] == 3 and summary["settings"] == load_defaults().to_dict()
    assert all((results / name).exists() for name in download.RESULT_FILES)
    for c in codes:
        pd.testing.assert_frame_equal(data.load_prices(prices, c), data.load_prices(data.DEFAULT_PRICES_DIR, c))


def test_a_code_that_is_a_reserved_windows_name_gets_a_safe_file_name(monkeypatch, tmp_path):
    """PRN (Perenti) cannot be a file name on Windows, so it is written and read as PRN_.csv."""
    assert data.price_path(tmp_path, "PRN") == tmp_path / "PRN_.csv"
    assert data.price_path(tmp_path, "BHP") == tmp_path / "BHP.csv"
    legacy = tmp_path / "PRN.csv"                         # written before the rule, on a Mac
    legacy.write_text("Date\n")
    assert data.price_path(tmp_path, "PRN") == (legacy if download.os.name != "nt" else tmp_path / "PRN_.csv")
    universe = tmp_path / "universe.csv"
    pd.DataFrame({"asx_code": ["PRN", "BHP"], "yahoo_symbol": ["PRN.AX", "BHP.AX"]}).to_csv(universe, index=False)
    monkeypatch.setattr(download, "fetch_batch", FakeYahoo({"PRN.AX": _raw("PRN"), "BHP.AX": _raw("BHP")}))
    prices = tmp_path / "prices" / "daily"
    assert download.download(prices, universe).ok
    assert sorted(p.name for p in prices.glob("*.csv")) == ["BHP.csv", "PRN_.csv"]
    assert len(data.load_prices(prices, "PRN")) == len(_raw("PRN"))
