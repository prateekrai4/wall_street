"""C-005: post-confirmation tests, holds, breakouts and the ex-dividend rule."""

import numpy as np

from rangescan.engine import Candidate, Prepared, track
from rangescan.settings import Settings

S, R, TOL, RESET = 10.0, 12.0, 0.1, 0.5
CONF = 5
MID = 11.0


def _prep(bars, dividends=None):
    """bars: list of (low, high, close); open is the previous close."""
    low = np.array([b[0] for b in bars], dtype=float)
    high = np.array([b[1] for b in bars], dtype=float)
    close = np.array([b[2] for b in bars], dtype=float)
    n = len(bars)
    return Prepared(
        dates=np.array([f"2024-01-{i + 1:02d}" for i in range(n)]),
        open=np.r_[close[0], close[:-1]], high=high, low=low, close=close,
        dividends=np.zeros(n) if dividends is None else np.asarray(dividends, dtype=float),
        atr=np.full(n, 0.2), trend=np.zeros(n, dtype=np.int8),
        low_pivots=np.empty(0, dtype=np.int64), high_pivots=np.empty(0, dtype=np.int64),
    )


# Bars 0-5 form the confirmed range: support touched on bar 2, resistance on bar 4,
# and price moved away from both before confirmation on bar 5.
PRE = [
    (MID - 0.2, MID + 0.2, MID),
    (MID - 0.2, MID + 0.2, MID),
    (S, MID, 10.4),          # support touch
    (10.6, MID, MID),        # moved away from support
    (MID, R, 11.6),          # resistance touch
    (MID - 0.1, 11.4, MID),  # moved away from resistance; confirmation day
]
CAND = Candidate(S, R, TOL, RESET, np.array([2]), np.array([4]))


def _track(bars, dividends=None, closes=2):
    return track(_prep(PRE + bars, dividends), Settings(breakout_closes=closes), CAND, CONF)


def test_holds_then_breakout_down():
    out = _track([
        (10.05, 10.4, 10.3),  # 6: support test starts
        (10.3, 10.8, 10.7),   # 7: moved away -> hold
        (11.0, 11.95, 11.8),  # 8: resistance test starts
        (11.2, 11.7, 11.4),   # 9: moved away -> hold
        (9.8, 10.2, 9.85),    # 10: support test, close below support - tol (1st)
        (9.6, 9.9, 9.7),      # 11: 2nd close below -> breakout down
        (11.0, 11.5, 11.2),   # 12: after the breakout, ignored
    ])
    assert (out["tests"], out["holds"]) == (3, 2)
    assert out["status"] == "broken_down"
    assert out["end_index"] == 11
    assert out["support_tests"] == [6, 10]
    assert out["resistance_tests"] == [8]


def test_breakout_up():
    out = _track([
        (11.0, 12.0, 11.9),   # 6: resistance test
        (11.9, 12.4, 12.3),   # 7: close above R + tol (1st)
        (12.1, 12.6, 12.5),   # 8: 2nd -> breakout up
    ])
    assert out["status"] == "broken_up"
    assert (out["tests"], out["holds"]) == (1, 0)


def test_open_at_data_end_and_unresolved_test_not_counted():
    out = _track([
        (10.05, 10.4, 10.3),  # support test
        (10.3, 10.8, 10.7),   # hold
        (10.05, 10.3, 10.2),  # another support test, unresolved at the end
    ])
    assert out["status"] == "open"
    assert out["end_index"] is None
    assert (out["tests"], out["holds"]) == (1, 1)


def test_single_close_beyond_does_not_break_when_two_required():
    out = _track([
        (9.7, 10.2, 9.8),     # one close below
        (9.9, 10.7, 10.6),    # back inside and moved away
    ])
    assert out["status"] == "open"


def test_resting_on_a_level_then_breaking_is_one_failed_test():
    out = _track([(10.05, 10.6, 10.3)] * 5 + [
        (9.7, 10.0, 9.8),     # 1st close below support - tol
        (9.6, 9.9, 9.7),      # 2nd -> breakout down
    ])
    assert out["support_tests"] == [6]
    assert (out["tests"], out["holds"]) == (1, 0)
    assert out["status"] == "broken_down"


def test_identical_hugging_bars_are_one_test_without_holds():
    # Closes reach support + reset (10.5) but not support + tol + reset (10.6)
    out = _track([(10.05, 10.6, 10.5)] * 10)
    assert out["support_tests"] == [6]
    assert (out["tests"], out["holds"]) == (0, 0)  # the one test is unresolved at the end
    assert out["status"] == "open"
    out = _track([(10.05, 10.6, 10.5)] * 10 + [(9.7, 10.0, 9.8), (9.6, 9.9, 9.7)])
    assert (out["tests"], out["holds"], out["status"]) == (1, 0, "broken_down")


def test_alternating_hugging_bars_are_one_test_without_holds():
    out = _track([(10.05, 10.4, 10.3), (10.05, 10.8, 10.55)] * 5 + [(9.7, 10.0, 9.8), (9.6, 9.9, 9.7)])
    assert out["support_tests"] == [6]
    assert (out["tests"], out["holds"], out["status"]) == (1, 0, "broken_down")


def test_close_clear_of_the_touch_zone_is_a_hold():
    out = _track([(10.05, 10.4, 10.3), (10.3, 10.7, 10.65)])   # above support + tol + reset (10.6)
    assert (out["tests"], out["holds"]) == (1, 1)


def test_bar_that_resolves_a_hold_does_not_start_a_new_test():
    out = _track([
        (10.05, 10.4, 10.3),  # 6: support test starts
        (10.05, 10.8, 10.7),  # 7: closes away -> hold; its low touches again but no new test
        (10.3, 10.8, 10.6),   # 8: stays away
    ])
    assert out["support_tests"] == [6]
    assert (out["tests"], out["holds"]) == (1, 1)
    assert out["status"] == "open"


def test_ex_dividend_drop_within_dividend_plus_tolerance_is_excused():
    bars = [
        (9.7, 10.1, 9.75),    # 6: ex-dividend day, excess 0.15 <= dividend 0.3
        (9.75, 10.0, 9.8),    # 7: next trading day, excess 0.10 <= 0.3
        (9.9, 10.6, 10.5),    # 8: recovers
    ]
    div = np.zeros(len(PRE) + len(bars))
    div[6] = 0.3
    out = _track(bars, div)
    assert out["status"] == "open"
    assert out["excused"] == [6, 7]


def test_ex_dividend_drop_larger_than_dividend_plus_tolerance_breaks():
    bars = [
        (9.3, 10.1, 9.4),     # 6: ex-dividend day, excess 0.5 > dividend 0.3
        (9.2, 9.5, 9.3),      # 7: excess 0.6 > 0.3 -> 2nd close -> breakout
    ]
    div = np.zeros(len(PRE) + len(bars))
    div[6] = 0.3
    out = _track(bars, div)
    assert out["status"] == "broken_down"
    assert out["excused"] == []


def test_ex_dividend_excuse_does_not_apply_two_days_later():
    bars = [
        (10.3, 10.8, 10.7),   # 6: ex-dividend day, no drop
        (10.3, 10.8, 10.7),   # 7
        (9.7, 10.1, 9.75),    # 8: two days later, not excused
        (9.7, 10.0, 9.8),     # 9: 2nd close -> breakout
    ]
    div = np.zeros(len(PRE) + len(bars))
    div[6] = 0.3
    out = _track(bars, div)
    assert out["status"] == "broken_down"
