"""C-006: Range Reliability Score and ranking order."""

import math
import warnings

import pandas as pd
import pytest

from rangescan.ranking import score_stocks, wilson_lower_bound

# Independent reference values: Wilson score interval, z = 1.644854 (90% two-sided)
REFERENCE = {(9, 10): 0.652281, (2, 2): 0.425031, (4, 5): 0.435293, (0, 3): 0.0, (30, 40): 0.624027}


@pytest.mark.parametrize("holds,tests", list(REFERENCE))
def test_wilson_matches_reference(holds, tests):
    assert wilson_lower_bound(holds, tests) == pytest.approx(REFERENCE[(holds, tests)], abs=1e-6)


def test_wilson_with_no_tests_is_nan():
    assert math.isnan(wilson_lower_bound(0, 0))


def _ranges(rows):
    return pd.DataFrame([
        {"asx_code": code, "horizon": "short", "range_no": i, "tests": t, "holds": h,
         "active_days": a, "status": "broken_down", "trend_at_confirmation": trend}
        for i, (code, t, h, a, trend) in enumerate(rows, 1)
    ])


STOCKS = pd.DataFrame({"asx_code": list("ABCDEFGH"), "trading_days": [1000] * 8})


def _ranked():
    ranges = _ranges([
        ("A", 10, 9, 50, "uptrend"),    # 9 of 10
        ("B", 2, 2, 50, "uptrend"),     # 2 of 2
        ("C", 1, 1, 50, "sideways"),    # 1 test -> insufficient
        ("D", 5, 4, 100, "sideways"),   # 4 of 5, more time in range than E
        ("E", 5, 4, 50, "sideways"),
        ("F", 2, 2, 15, "sideways"),    # F: 4 of 5 over two ranges
        ("F", 3, 2, 15, "sideways"),
        ("G", 5, 4, 30, "sideways"),    # G: 4 of 5 in one range, same time as F
    ])
    return score_stocks(ranges, STOCKS, "short")


def test_more_evidence_outranks_perfect_small_sample():
    table = _ranked().set_index("asx_code")
    assert table.loc["A", "rank"] < table.loc["B", "rank"]


def test_ties_break_on_time_in_range_then_number_of_ranges():
    order = _ranked()["asx_code"].tolist()
    assert order.index("D") < order.index("E")       # same score, more time in range
    assert order.index("F") < order.index("G")       # same score and time, more ranges


def test_insufficient_evidence_marked_and_ranked_last():
    table = _ranked().set_index("asx_code")
    assert bool(table.loc["C", "insufficient_evidence"])
    assert math.isnan(table.loc["C", "score"])
    assert bool(table.loc["H", "insufficient_evidence"])   # no ranges at all
    assert table.loc["H", "ranges"] == 0
    sufficient = table[~table["insufficient_evidence"]]
    assert sufficient["rank"].max() < table.loc["C", "rank"]


def test_empty_selection_ranks_without_dtype_warnings():
    empty = _ranges([("A", 10, 9, 50, "uptrend")]).iloc[0:0].astype(object)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        table = score_stocks(empty, STOCKS, "long", "unlabelled")
    assert len(table) == len(STOCKS)
    assert (table[["ranges", "tests", "holds", "open_ranges"]] == 0).all().all()
    assert table["insufficient_evidence"].all()


def test_trend_filter_rescores_on_matching_ranges_only():
    ranges = _ranges([("A", 10, 9, 50, "uptrend"), ("A", 5, 0, 50, "sideways")])
    stocks = STOCKS.iloc[:1]
    up = score_stocks(ranges, stocks, "short", "uptrend").iloc[0]
    every = score_stocks(ranges, stocks, "short", "all").iloc[0]
    assert (up["tests"], up["holds"]) == (10, 9)
    assert (every["tests"], every["holds"]) == (15, 9)
