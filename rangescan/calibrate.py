"""Calibration study for the named detection options.

Each grid combination is scored on data up to the calibration end date and
then confirmed on ranges confirmed afterwards. The combination with the
highest pooled post-confirmation hold rate that passes the synthetic guard
rail and yields enough ranges is chosen, provided its holdout hold rate stays
within 10 percentage points; otherwise the most stable eligible combination
is chosen and the fallback recorded.
"""

from __future__ import annotations

import itertools
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import data, engine, hygiene, pipeline, synthetic
from .settings import NAMED_OPTIONS, PROJECT_ROOT, Settings, from_options

CALIBRATION_END = "2024-12-31"
HOLDOUT_START = "2025-01-01"
MIN_RANGES = 20
STABILITY_PP = 0.10
SYNTH_SERIES = 100
SYNTH_MIN_RECOVERY = 0.95
SYNTH_MAX_FALSE_POSITIVE = 0.04  # stricter than the 5% acceptance limit to leave margin

# 24 combinations at about 27 seconds each keeps the study well inside the
# 30-minute limit on a single check. The breakout rule is held at 2 closes:
# a single close beyond the band is too often a one-day poke.
GRID = {
    "swing_strength": [3, 5],
    "tolerance_atr": [0.35, 0.6, 0.8],
    "min_inside_share": [0.85, 0.90],
    "breakout_closes": [2],
    "reset_atr": [1.0],
    "min_width_atr": [2.5, 3.5],
}
DEFAULT_OUT = PROJECT_ROOT / "results" / "calibration"


def grid_settings(grid: dict = GRID) -> list[Settings]:
    keys = list(NAMED_OPTIONS)
    combos = itertools.product(*(grid[k] for k in keys))
    return [from_options(dict(zip(keys, values))) for values in combos]


def synthetic_guard(settings: Settings, n: int = SYNTH_SERIES) -> tuple[float, float]:
    """(recovery rate on triangle ranges, false-positive rate on trends)."""
    hits = 0
    for seed in range(n):
        df, s, r = synthetic.triangle_range(seed)
        found = engine.analyse(hygiene.clean(df, "SYN")[0], settings)
        hits += any(abs(x["support"] - s) <= x["tolerance"] and abs(x["resistance"] - r) <= x["tolerance"] for x in found)
    false_pos = sum(bool(engine.analyse(hygiene.clean(synthetic.drift_trend(seed), "SYN")[0], settings)) for seed in range(n))
    return hits / n, false_pos / n


def evaluate(settings: Settings, codes, prices_dir, workers) -> dict:
    calib = pipeline.tables(pipeline.analyse_universe(codes, prices_dir, settings, CALIBRATION_END, workers))[0]
    full = pipeline.tables(pipeline.analyse_universe(codes, prices_dir, settings, None, workers))[0]
    holdout = full[full["confirmation_date"] >= HOLDOUT_START]
    c_tests, c_holds, c_rate = pipeline.pooled_hold_rate(calib)
    h_tests, h_holds, h_rate = pipeline.pooled_hold_rate(holdout)
    recovery, false_pos = synthetic_guard(settings)
    return {
        **settings.named_options(),
        "calib_ranges": int(len(calib)), "calib_tests": c_tests, "calib_holds": c_holds, "calib_hold_rate": c_rate,
        "holdout_ranges": int(len(holdout)), "holdout_tests": h_tests, "holdout_holds": h_holds,
        "holdout_hold_rate": h_rate,
        "holdout_minus_calib": h_rate - c_rate if np.isfinite(c_rate) and np.isfinite(h_rate) else np.nan,
        "synthetic_recovery": recovery, "synthetic_false_positive": false_pos,
    }


def choose(table: pd.DataFrame) -> tuple[pd.Series | None, dict]:
    eligible = table[
        (table["synthetic_recovery"] >= SYNTH_MIN_RECOVERY)
        & (table["synthetic_false_positive"] <= SYNTH_MAX_FALSE_POSITIVE)
        & (table["calib_ranges"] >= MIN_RANGES)
        & table["calib_hold_rate"].notna()
    ]
    if eligible.empty:
        return None, {"reason": "no grid combination met the synthetic guard rail and minimum range count"}
    best = eligible.sort_values(["calib_hold_rate", "calib_ranges", "combo"], ascending=[False, False, True]).iloc[0]
    diff = best["holdout_minus_calib"]
    if np.isfinite(diff) and abs(diff) <= STABILITY_PP:
        return best, {"fallback_used": False, "reason": "best calibration hold rate is stable on the holdout"}
    stable = eligible.assign(abs_diff=eligible["holdout_minus_calib"].abs()).dropna(subset=["abs_diff"])
    if stable.empty:
        return best, {"fallback_used": False, "reason": "no holdout tests available to judge stability"}
    pick = stable.sort_values(["abs_diff", "calib_hold_rate", "combo"], ascending=[True, False, True]).iloc[0]
    return pick, {"fallback_used": True, "reason": "best combination moved more than 10 percentage points on the holdout; most stable eligible combination chosen"}


def run(
    out_dir: Path = DEFAULT_OUT,
    universe_path: Path = data.DEFAULT_UNIVERSE,
    prices_dir: Path = data.DEFAULT_PRICES_DIR,
    grid: dict = GRID,
    workers: int | None = None,
) -> dict:
    codes = data.load_universe(universe_path)["asx_code"].tolist()
    rows = []
    combos = grid_settings(grid)
    for i, settings in enumerate(combos, 1):
        print(f"[calibrate] {i}/{len(combos)} {settings.named_options()}", flush=True)
        rows.append({"combo": i, **evaluate(settings, codes, prices_dir, workers)})
    table = pd.DataFrame(rows)
    pick, decision = choose(table)

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    table.to_csv(out_dir / "sensitivity.csv", index=False, float_format="%.6f", lineterminator="\n")
    if pick is None:
        chosen = Settings()
        stability = {"chosen_combo": None, "within_10pp": None, "fallback_used": True,
                     "reason": decision["reason"] + "; provisional defaults kept"}
    else:
        chosen = from_options({k: pick[k] for k in NAMED_OPTIONS})
        diff = pick["holdout_minus_calib"]
        stability = {
            "chosen_combo": int(pick["combo"]),
            "calib_hold_rate": round(float(pick["calib_hold_rate"]), 6),
            "holdout_hold_rate": None if not np.isfinite(pick["holdout_hold_rate"]) else round(float(pick["holdout_hold_rate"]), 6),
            "difference_pp": None if not np.isfinite(diff) else round(float(diff) * 100, 3),
            "within_10pp": bool(np.isfinite(diff) and abs(diff) <= STABILITY_PP),
            **decision,
        }
    stability.update({"calibration_end": CALIBRATION_END, "holdout_start": HOLDOUT_START, "combinations": len(table)})
    (out_dir / "stability.json").write_text(json.dumps(stability, indent=2, sort_keys=True) + "\n")
    (out_dir / "chosen_settings.json").write_text(json.dumps(
        {"settings": chosen.named_options(), "source": "calibration study", "stability": stability},
        indent=2, sort_keys=True,
    ) + "\n")
    return stability
