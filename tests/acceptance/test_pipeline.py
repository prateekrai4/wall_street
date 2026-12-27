"""C-008: the full-universe pipeline run and its outputs.

Runs after `python -m rangescan run` has written results/.
"""

import json
from pathlib import Path

import pandas as pd
import pytest

from rangescan import data, pipeline
from rangescan.settings import load_defaults

RESULTS = pipeline.DEFAULT_OUT
FILES = ["ranges.csv", "scores.csv", "data_quality.csv", "run_summary.json"]
NO_DATA = {"ASK", "IFL", "NSR", "QOR", "QUB", "RUL"}
SHORT_HISTORY = {"MFG", "BJY", "AXQ", "VAU", "OML"}


@pytest.fixture(scope="module")
def summary():
    return json.loads((RESULTS / "run_summary.json").read_text())


def test_all_result_files_written():
    for name in FILES:
        assert (RESULTS / name).is_file(), name


def test_every_universe_stock_processed_or_skipped(summary):
    universe = data.load_universe()
    assert summary["universe_size"] == len(universe) == 330
    assert summary["processed"] + summary["skipped"] == summary["universe_size"]
    scores = pd.read_csv(RESULTS / "scores.csv", dtype={"asx_code": str}, keep_default_na=False)
    processed = set(scores["asx_code"])
    skipped = {s["asx_code"] for s in summary["skipped_stocks"]}
    assert processed | skipped == set(universe["asx_code"])
    assert not processed & skipped


def test_no_data_and_short_history_stocks_skipped_with_reasons(summary):
    reasons = {s["asx_code"]: s["reason"] for s in summary["skipped_stocks"]}
    for code in NO_DATA:
        assert reasons.get(code) == "no price file", code
    for code in SHORT_HISTORY:
        assert reasons.get(code, "").startswith("short history"), code


def test_summary_reports_counts_and_return_triggers(summary):
    assert set(summary["ranges_by_horizon"]) == {"short", "long"}
    for horizon in ("short", "long"):
        by_trend = summary["ranges_by_horizon_and_trend"][horizon]
        assert set(by_trend) == {"uptrend", "downtrend", "sideways", "unlabelled"}
        assert sum(by_trend.values()) == summary["ranges_by_horizon"][horizon]
    assert summary["ranges_total"] == sum(summary["ranges_by_horizon"].values())
    triggers = summary["return_triggers"]
    assert set(triggers) == {"fewer_than_20_ranges", "uptrend_and_downtrend_both_empty",
                             "over_10pct_missing_or_unusable", "any_fired"}
    ranges = pd.read_csv(RESULTS / "ranges.csv", dtype={"asx_code": str}, keep_default_na=False)
    assert len(ranges) == summary["ranges_total"]


def test_run_used_the_default_settings(summary):
    assert summary["settings"] == load_defaults().to_dict()


def test_duplicate_universe_tickers_processed_once(tmp_path):
    src = pd.read_csv(data.DEFAULT_UNIVERSE, dtype=str, keep_default_na=False)
    picked = src[src["asx_code"].isin(["CBA", "BHP", "NAN"])]
    dup = pd.concat([picked, picked.iloc[:1], picked.iloc[:1]], ignore_index=True)
    universe = tmp_path / "universe.csv"
    dup.to_csv(universe, index=False)
    summary = pipeline.run(load_defaults(), universe_path=universe, out_dir=tmp_path / "out", workers=1)
    assert summary["universe_size"] == 3
    assert summary["processed"] == 3
    ranges = pd.read_csv(tmp_path / "out" / "ranges.csv", dtype={"asx_code": str}, keep_default_na=False)
    assert not ranges.duplicated(["asx_code", "horizon", "range_no"]).any()


def test_rerun_with_unchanged_settings_is_byte_identical(tmp_path):
    out = tmp_path / "rerun"
    pipeline.run(load_defaults(), out_dir=out)
    for name in FILES:
        assert (out / name).read_bytes() == (RESULTS / name).read_bytes(), name
