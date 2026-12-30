"""Downloading daily prices from Yahoo Finance and refreshing the results.

Only fetch_batch() touches the network, and it sends nothing but the Yahoo symbols
from the universe file. Everything else works on folders: new prices are written to
a staging folder and swapped in only when enough stocks arrive, the replaced folder
is kept as one previous copy, and the scan writes to its own staging folder before
its files replace the results (the old result files are backed up until all four
are in place). A failed scan puts the previous prices back, so prices and results
match.

The app runs an update as a background job (start()), so a click or rerun on the
page cannot interrupt it, and a second press while one runs does nothing.
"""

from __future__ import annotations

import itertools
import json
import os
import shutil
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import pandas as pd

from . import data, pipeline
from .settings import Settings, from_options, load_defaults

# The settings of the original download, so new files match the cached ones
PERIOD, INTERVAL = "5y", "1d"
BATCH_SIZE = 50
MIN_SUCCESS = 0.9          # share of requested stocks that must arrive before the prices are replaced
RETRY_PAUSE = 3            # seconds before failed stocks are retried, one at a time, once each
RENAME_TRIES, RENAME_WAIT = 10, 0.5   # Windows can hold a just-written file briefly (antivirus, indexer)
FILE_COLUMNS = ["Open", "High", "Low", "Close", "Adj Close", "Volume", "Dividends", "Stock Splits"]
PRICE_FIELDS = ["Open", "High", "Low", "Close", "Adj Close", "Volume"]
ACTION_FIELDS = ["Dividends", "Stock Splits"]
REPORT_NAME = "update_report.json"
# run_summary.json goes last: the app treats its presence as "results exist"
RESULT_FILES = ["ranges.csv", "scores.csv", "data_quality.csv", "run_summary.json"]

Progress = Callable[[float, str], None]

_lock = threading.Lock()


class MissingLibrary(RuntimeError):
    """The yfinance library is not installed."""


@dataclass
class Outcome:
    ok: bool
    message: str
    requested: int = 0
    succeeded: int = 0
    failed: list[str] = field(default_factory=list)   # ASX codes
    latest_date: str | None = None
    busy: bool = False


def cache_dir(prices_dir: Path | str) -> Path:
    """yfinance's own cache, kept next to the prices folder rather than in a system folder."""
    return Path(prices_dir).parent / "yfinance_cache"


def staging_dir(folder: Path | str) -> Path:
    folder = Path(folder)
    return folder.with_name(folder.name + ".partial")


def previous_dir(folder: Path | str) -> Path:
    folder = Path(folder)
    return folder.with_name(folder.name + ".previous")


def fetch_batch(symbols: list[str], cache: Path) -> dict[str, pd.DataFrame]:
    """Daily bars for each Yahoo symbol, as yfinance returns them. The only network call."""
    try:
        import yfinance as yf
    except ImportError as err:
        raise MissingLibrary("The yfinance library is not installed, so prices cannot be downloaded. "
                             "Install it with: .venv/bin/pip install yfinance") from err
    cache.mkdir(parents=True, exist_ok=True)
    yf.set_tz_cache_location(str(cache))
    frame = yf.download(symbols, period=PERIOD, interval=INTERVAL, auto_adjust=False, actions=True,
                        group_by="ticker", threads=True, progress=False)
    if frame is None or frame.empty:
        return {}
    if not isinstance(frame.columns, pd.MultiIndex):
        return {symbols[0]: frame} if len(symbols) == 1 else {}
    present = set(frame.columns.get_level_values(0))
    return {s: frame[s] for s in symbols if s in present}


def to_file_frame(raw: pd.DataFrame) -> pd.DataFrame:
    """Bars in the cached file layout, dated by day.

    Rows with no prices are dropped unless a dividend or split falls on that day.
    """
    frame = raw.reindex(columns=FILE_COLUMNS)
    has_price = frame[PRICE_FIELDS].notna().any(axis=1)
    has_action = frame[ACTION_FIELDS].fillna(0).ne(0).any(axis=1)
    frame = frame[has_price | has_action]
    index = pd.DatetimeIndex(frame.index)
    if index.tz is not None:
        index = index.tz_localize(None)
    frame.index = index.strftime("%Y-%m-%d")
    frame.index.name = "Date"
    return frame


def latest_price_date(prices_dir: Path | str) -> str | None:
    """The newest date in any price file, read from each file's last line."""
    latest = None
    for path in Path(prices_dir).glob("*.csv"):
        lines = path.read_text().strip().splitlines()
        if len(lines) > 1:
            day = lines[-1].split(",", 1)[0]
            latest = max(latest, day) if latest else day
    return latest


def _note(progress: Progress | None, share: float, text: str) -> None:
    if progress is not None:
        progress(min(max(share, 0.0), 1.0), text)


def _remove(folder: Path) -> None:
    """Delete one of this module's own staging or previous-copy folders, and nothing else."""
    if not folder.name.endswith((".partial", ".previous")):
        raise ValueError(f"Refusing to delete {folder}")
    if folder.exists():
        shutil.rmtree(folder)


def _tidy(folder: Path) -> None:
    """Remove a leftover staging or backup folder once its job has succeeded; a failure here changes nothing."""
    try:
        _remove(folder)
    except OSError:
        pass   # e.g. Windows still holds a file; the next update clears it


def _rename(source: Path, target: Path) -> None:
    """Move a file or folder, retrying briefly while Windows holds it open."""
    for attempt in range(RENAME_TRIES):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == RENAME_TRIES - 1:
                raise
            time.sleep(RENAME_WAIT)


def _fetch(symbols: list[str], cache: Path) -> dict[str, pd.DataFrame]:
    """fetch_batch with every stock that came back empty, or a batch that raised, left out."""
    try:
        got = fetch_batch(symbols, cache)
    except MissingLibrary:
        raise
    except Exception:
        return {}
    frames = {}
    for symbol in symbols:
        if symbol in got and got[symbol] is not None:
            frame = to_file_frame(got[symbol])
            if not frame.empty:
                frames[symbol] = frame
    return frames


def download(prices_dir: Path | str, universe_path: Path | str = data.DEFAULT_UNIVERSE,
             progress: Progress | None = None) -> Outcome:
    """Fetch every universe stock into a staging folder; swap it in when enough stocks arrive.

    Below MIN_SUCCESS, or when anything raises part-way, the current prices are left as they were.
    """
    prices_dir = Path(prices_dir)
    universe = data.load_universe(universe_path)
    codes = dict(zip(universe["yahoo_symbol"], universe["asx_code"]))
    symbols = list(codes)
    needed = MIN_SUCCESS * len(symbols)
    cache = cache_dir(prices_dir)
    staging = staging_dir(prices_dir)
    _remove(staging)   # leftovers from an interrupted download
    try:
        frames: dict[str, pd.DataFrame] = {}
        batches = [symbols[i:i + BATCH_SIZE] for i in range(0, len(symbols), BATCH_SIZE)]
        for i, batch in enumerate(batches):
            _note(progress, 0.8 * i / len(batches), f"Downloading prices: {i * BATCH_SIZE} of {len(symbols)} stocks")
            frames.update(_fetch(batch, cache))
        missing = [s for s in symbols if s not in frames]
        if missing:
            _note(progress, 0.8, f"Retrying {len(missing)} stocks one at a time")
            time.sleep(RETRY_PAUSE)
            for i, symbol in enumerate(missing):
                if len(frames) + len(missing) - i < needed:
                    break   # 90% can no longer be reached, so stop asking Yahoo
                frames.update(_fetch([symbol], cache))

        failed = sorted(codes[s] for s in symbols if s not in frames)
        latest = max((f.index.max() for f in frames.values()), default=None)
        outcome = Outcome(True, "", len(symbols), len(frames), failed, latest)
        if len(frames) < needed:
            outcome.ok = False
            outcome.message = (f"Only {len(frames)} of {len(symbols)} stocks downloaded ({len(failed)} failed), "
                               "so the previous prices are kept.")
            return outcome

        _note(progress, 0.85, "Saving prices and analysing them")
        staging.mkdir(parents=True)
        for symbol, frame in frames.items():
            frame.to_csv(data.price_path(staging, codes[symbol]), lineterminator="\n")
        report = {"run_timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "period": PERIOD, "interval": INTERVAL, "requested": len(symbols), "succeeded": len(frames),
                  "failed": failed, "latest_date": latest}
        (staging / REPORT_NAME).write_text(json.dumps(report, indent=2) + "\n")
        _swap_in(prices_dir, staging)
    finally:
        _remove(staging)
    outcome.message = (f"Downloaded {outcome.succeeded} of {outcome.requested} stocks, up to {latest}."
                       + (f" No data for {', '.join(failed)}." if failed else ""))
    return outcome


def _swap_in(prices_dir: Path, staging: Path) -> None:
    """Staging becomes the prices folder; the replaced folder becomes the single previous copy."""
    previous = previous_dir(prices_dir)
    if prices_dir.exists():
        _remove(previous)
        _rename(prices_dir, previous)
    try:
        _rename(staging, prices_dir)
    except OSError:
        if previous.exists() and not prices_dir.exists():
            _rename(previous, prices_dir)
        raise


def _restore_previous(prices_dir: Path) -> bool:
    """Put the previous copy back in place of the newest prices. False when there is no previous copy."""
    previous = previous_dir(prices_dir)
    if not previous.exists():
        return False
    discarded = staging_dir(prices_dir)
    _remove(discarded)
    _rename(prices_dir, discarded)
    _rename(previous, prices_dir)
    _remove(discarded)
    return True


def scan_settings(results_dir: Path | str) -> Settings:
    """The settings recorded in the current results, or the calibrated defaults when there are none."""
    summary = Path(results_dir) / "run_summary.json"
    if summary.exists():
        return from_options(json.loads(summary.read_text()).get("settings", {}))
    return load_defaults()


def _replace_results(staging: Path, results_dir: Path) -> None:
    """Move the scan's files into the results folder, all or none.

    The current files are moved to a backup folder first and moved back if any step fails.
    """
    backup = previous_dir(results_dir)
    if backup.exists() and any(backup.iterdir()):
        raise RuntimeError(f"old results from an earlier failed update are still in {backup}; "
                           "move them back into the results folder or delete that folder, then try again")
    _remove(backup)
    backup.mkdir(parents=True)
    results_dir.mkdir(parents=True, exist_ok=True)
    moved, replaced = [], False
    try:
        for name in RESULT_FILES:
            if (results_dir / name).exists():
                _rename(results_dir / name, backup / name)
            moved.append(name)
            _rename(staging / name, results_dir / name)
        replaced = True
    except BaseException as err:
        try:
            for name in moved:
                if (backup / name).exists():
                    _rename(backup / name, results_dir / name)
                elif (results_dir / name).exists():
                    (results_dir / name).unlink()   # a new file with no old one to restore
        except OSError as rollback_err:
            raise RuntimeError(f"{err}; the old results could not all be moved back ({rollback_err}) "
                               f"and are in {backup}") from err
        raise
    finally:
        if replaced or not any(backup.iterdir()):   # never delete old results that could not be moved back
            _tidy(backup)


def rescan(prices_dir: Path | str, results_dir: Path | str,
           universe_path: Path | str = data.DEFAULT_UNIVERSE) -> None:
    """Scan into a staging folder, then replace the result files together."""
    results_dir = Path(results_dir)
    staging = staging_dir(results_dir)
    _remove(staging)
    try:
        pipeline.run(scan_settings(results_dir), universe_path=Path(universe_path), prices_dir=Path(prices_dir),
                     out_dir=staging)
        _replace_results(staging, results_dir)
    finally:
        _tidy(staging)


def update(prices_dir: Path | str, results_dir: Path | str, progress: Progress | None = None,
           universe_path: Path | str = data.DEFAULT_UNIVERSE) -> Outcome:
    """Download new prices, then rescan. Does nothing while another update runs."""
    if not _lock.acquire(blocking=False):
        return Outcome(False, "An update is already running.", busy=True)
    try:
        try:
            outcome = download(prices_dir, universe_path, progress)
        except MissingLibrary as err:
            return Outcome(False, str(err))
        except Exception as err:
            return Outcome(False, f"The download stopped ({err}), so the previous prices are kept.")
        if not outcome.ok:
            return outcome
        # No progress call from the swap until the results are in place, so nothing interrupts in between
        try:
            rescan(prices_dir, results_dir, universe_path)
        except BaseException as err:
            try:
                restored = _restore_previous(Path(prices_dir))
                note = ", so the previous prices were put back." if restored else "."
            except Exception as restore_err:
                note = (f", and the previous prices could not be put back ({restore_err}); "
                        f"they are in {previous_dir(prices_dir)}.")
            if not isinstance(err, Exception):
                raise
            outcome.ok = False
            outcome.message = f"The scan failed ({err}){note}"
        _note(progress, 1.0, "Done")
        return outcome
    finally:
        _lock.release()


def analyse(prices_dir: Path | str, results_dir: Path | str, progress: Progress | None = None,
            universe_path: Path | str = data.DEFAULT_UNIVERSE) -> Outcome:
    """Scan prices that are already here (no download)."""
    if not _lock.acquire(blocking=False):
        return Outcome(False, "An update is already running.", busy=True)
    try:
        _note(progress, 0.1, "Analysing prices")
        try:
            rescan(prices_dir, results_dir, universe_path)
        except Exception as err:
            return Outcome(False, f"The scan failed ({err}).")
        _note(progress, 1.0, "Done")
        return Outcome(True, "Analysed the prices.", latest_date=latest_price_date(prices_dir))
    finally:
        _lock.release()


# --- Background jobs --------------------------------------------------------------------------------------

@dataclass
class Job:
    """One update or analysis running in its own thread; the page polls it."""
    id: int
    kind: str
    share: float = 0.0
    text: str = "Starting"
    outcome: Outcome | None = None
    caches_cleared: bool = False
    thread: threading.Thread | None = None

    @property
    def done(self) -> bool:
        return self.outcome is not None


_job: Job | None = None
_job_lock = threading.Lock()
_job_ids = itertools.count(1)
JOBS = {"update": update, "analyse": analyse}


def current_job() -> Job | None:
    """The running job, or the last one to finish."""
    return _job


def start(kind: str, prices_dir: Path | str, results_dir: Path | str,
          universe_path: Path | str = data.DEFAULT_UNIVERSE) -> Job:
    """Run update or analyse in a background thread. While one runs, return it instead of starting another."""
    global _job
    with _job_lock:
        if _job is not None and not _job.done:
            return _job
        job = Job(next(_job_ids), kind)

        def progress(share: float, text: str) -> None:
            job.share, job.text = share, text

        def run() -> None:
            try:
                job.outcome = JOBS[kind](prices_dir, results_dir, progress=progress, universe_path=universe_path)
            except BaseException as err:   # the outcome must always be set, or the page would wait forever
                job.outcome = Outcome(False, f"The update stopped unexpectedly ({err}).")

        # Not a daemon (Streamlit's script threads are), so quitting the app lets a running update finish
        job.thread = threading.Thread(target=run, name=f"rangescan-{kind}-{job.id}", daemon=False)
        job.thread.start()
        _job = job   # only once it is really running, or the page would wait for a job that never started
        return job
