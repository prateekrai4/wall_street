"""C-009: calibration outputs and their use as pipeline defaults.

Runs after `python -m rangescan calibrate` and `python -m rangescan run`.
"""

import json

import pandas as pd

from rangescan import calibrate, pipeline
from rangescan.settings import CALIBRATED_SETTINGS_PATH, NAMED_OPTIONS, load_defaults

OUT = calibrate.DEFAULT_OUT


def test_calibration_files_written():
    for name in ("chosen_settings.json", "sensitivity.csv", "stability.json"):
        assert (OUT / name).is_file(), name
    assert OUT / "chosen_settings.json" == CALIBRATED_SETTINGS_PATH


def test_grid_holds_breakout_at_two_closes_and_extends_tolerance():
    assert calibrate.GRID["breakout_closes"] == [2]
    assert 0.8 in calibrate.GRID["tolerance_atr"]
    table = pd.read_csv(OUT / "sensitivity.csv")
    assert set(table["breakout_closes"]) == {2}
    assert 0.8 in set(table["tolerance_atr"].round(6))
    assert load_defaults().breakout_closes == 2


def test_sensitivity_table_covers_the_grid():
    table = pd.read_csv(OUT / "sensitivity.csv")
    assert len(table) == len(calibrate.grid_settings())
    for col in (*NAMED_OPTIONS, "calib_hold_rate", "holdout_hold_rate", "holdout_minus_calib",
                "calib_ranges", "synthetic_recovery", "synthetic_false_positive"):
        assert col in table.columns, col


def test_stability_result_recorded():
    stability = json.loads((OUT / "stability.json").read_text())
    for key in ("within_10pp", "fallback_used", "reason", "calibration_end", "holdout_start"):
        assert key in stability, key
    if stability["chosen_combo"] is not None:
        row = pd.read_csv(OUT / "sensitivity.csv").set_index("combo").loc[stability["chosen_combo"]]
        chosen = json.loads((OUT / "chosen_settings.json").read_text())["settings"]
        for name in NAMED_OPTIONS:
            assert float(row[name]) == float(chosen[name]), name


def test_pipeline_defaults_are_the_chosen_settings():
    chosen = json.loads((OUT / "chosen_settings.json").read_text())["settings"]
    assert load_defaults().named_options() == chosen
    summary = json.loads((pipeline.DEFAULT_OUT / "run_summary.json").read_text())
    assert {k: summary["settings"][k] for k in NAMED_OPTIONS} == chosen
