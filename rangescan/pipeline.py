"""Run the engine over the universe and write the result files."""

from __future__ import annotations

import json
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from . import data, engine, hygiene, ranking
from .settings import PROJECT_ROOT, Settings

DEFAULT_OUT = PROJECT_ROOT / "results"
MIN_HISTORY_DAYS = 250
FLOAT_FORMAT = "%.6f"

RANGE_COLUMNS = [
    "asx_code", "horizon", "range_no", "support", "resistance", "tolerance", "width_pct",
    "first_touch_date", "last_touch_date", "confirmation_date",
    "support_touches", "resistance_touches", "support_touch_dates", "resistance_touch_dates",
    "trend_at_confirmation", "share_uptrend", "share_downtrend", "share_sideways", "share_unlabelled",
    "tests", "holds", "hold_rate", "status", "breakout_direction", "end_date",
    "active_days", "duration_days", "support_test_dates", "resistance_test_dates", "excused_exdiv_dates",
]
QUALITY_COLUMNS = ["asx_code", "date", "issue", "action", "detail"]


def load_clean(prices_dir: Path, code: str, end_date: str | None = None, min_days: int = MIN_HISTORY_DAYS):
    """Cleaned bars, hygiene issues, and a skip reason (None when usable)."""
    raw = data.load_prices(prices_dir, code)
    if raw is None:
        return None, [], "no price file"
    if end_date is not None:
        raw = raw[raw["date"] <= pd.Timestamp(end_date)].reset_index(drop=True)
    cleaned, issues = hygiene.clean(raw, code)
    if len(cleaned) < min_days:
        return None, issues, f"short history: {len(cleaned)} trading days after cleaning (minimum {min_days})"
    return cleaned, issues, None


def analyse_one(args) -> dict:
    code, prices_dir, settings, end_date = args
    cleaned, issues, skip = load_clean(Path(prices_dir), code, end_date)
    if skip:
        return {"asx_code": code, "skip": skip, "issues": issues, "ranges": [], "trading_days": 0}
    ranges = [{"asx_code": code, **r} for r in engine.analyse(cleaned, settings)]
    return {"asx_code": code, "skip": None, "issues": issues, "ranges": ranges, "trading_days": len(cleaned)}


def analyse_universe(codes, prices_dir, settings: Settings, end_date: str | None = None, workers: int | None = None):
    jobs = [(c, str(prices_dir), settings, end_date) for c in codes]
    workers = workers or max(1, min(16, (os.cpu_count() or 2) - 1))
    if workers == 1:
        results = [analyse_one(j) for j in jobs]
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(analyse_one, jobs, chunksize=4))
    return sorted(results, key=lambda r: r["asx_code"])


def tables(results) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, list[dict]]:
    ranges = pd.DataFrame([r for res in results for r in res["ranges"]], columns=RANGE_COLUMNS)
    quality = pd.DataFrame([i for res in results for i in res["issues"]], columns=QUALITY_COLUMNS)
    stocks = pd.DataFrame(
        [{"asx_code": r["asx_code"], "trading_days": r["trading_days"]} for r in results if not r["skip"]],
        columns=["asx_code", "trading_days"],
    )
    skipped = [{"asx_code": r["asx_code"], "reason": r["skip"]} for r in results if r["skip"]]
    return ranges, quality, stocks, skipped


def summarise(universe_size: int, ranges: pd.DataFrame, stocks: pd.DataFrame, skipped: list, settings: Settings) -> dict:
    by_horizon = {h: int((ranges["horizon"] == h).sum()) for h in engine.HORIZONS}
    by_trend = {
        h: {t: int(((ranges["horizon"] == h) & (ranges["trend_at_confirmation"] == t)).sum())
            for t in ranking.TREND_FILTERS[1:]}
        for h in engine.HORIZONS
    }
    trend_totals = ranges["trend_at_confirmation"].value_counts()
    missing_share = len(skipped) / universe_size if universe_size else 0.0
    triggers = {
        "fewer_than_20_ranges": int(len(ranges)) < 20,
        "uptrend_and_downtrend_both_empty": int(trend_totals.get("uptrend", 0)) == 0
        and int(trend_totals.get("downtrend", 0)) == 0,
        "over_10pct_missing_or_unusable": missing_share > 0.10,
    }
    triggers["any_fired"] = any(triggers.values())
    return {
        "universe_size": universe_size,
        "processed": int(len(stocks)),
        "skipped": len(skipped),
        "skipped_stocks": skipped,
        "data_coverage": round(len(stocks) / universe_size, 6) if universe_size else 0.0,
        "ranges_total": int(len(ranges)),
        "ranges_by_horizon": by_horizon,
        "ranges_by_horizon_and_trend": by_trend,
        "return_triggers": triggers,
        "settings": settings.to_dict(),
    }


def write_outputs(out_dir: Path, ranges, scores, quality, summary) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    ranges.to_csv(out_dir / "ranges.csv", index=False, float_format=FLOAT_FORMAT, lineterminator="\n")
    scores.to_csv(out_dir / "scores.csv", index=False, float_format=FLOAT_FORMAT, lineterminator="\n")
    quality.to_csv(out_dir / "data_quality.csv", index=False, lineterminator="\n")
    (out_dir / "run_summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")


def run(
    settings: Settings,
    universe_path: Path = data.DEFAULT_UNIVERSE,
    prices_dir: Path = data.DEFAULT_PRICES_DIR,
    out_dir: Path = DEFAULT_OUT,
    workers: int | None = None,
) -> dict:
    universe = data.load_universe(universe_path)
    results = analyse_universe(universe["asx_code"].tolist(), prices_dir, settings, workers=workers)
    ranges, quality, stocks, skipped = tables(results)
    scores = ranking.score_all(ranges, stocks)
    summary = summarise(len(universe), ranges, stocks, skipped, settings)
    write_outputs(Path(out_dir), ranges, scores, quality, summary)
    return summary


def pooled_hold_rate(ranges: pd.DataFrame) -> tuple[int, int, float]:
    tests, holds = int(ranges["tests"].sum()), int(ranges["holds"].sum())
    return tests, holds, (holds / tests if tests else np.nan)
