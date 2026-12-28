"""Walk-forward detection and scoring of flat support/resistance ranges.

The engine steps through history one trading day at a time. On day d it only
uses prices up to d and swing points already known by d (a swing point at bar
i becomes known on bar i + swing_strength). A range is confirmed on the first
day the Strict rules hold; from then on each return to a level is a test that
either holds (price moves away again) or fails (breakout).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .indicators import TREND_NAMES, UNLABELLED, atr, trend_state
from .pivots import swing_points
from .settings import LONG_MAX_SPAN, LONG_MIN_SPAN, SHORT_MAX_SPAN, Settings

HORIZONS = ("short", "long")
MAX_CANDIDATES_PER_SIDE = 3


@dataclass
class Prepared:
    dates: np.ndarray
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    dividends: np.ndarray
    atr: np.ndarray
    trend: np.ndarray
    low_pivots: np.ndarray
    high_pivots: np.ndarray

    @property
    def n(self) -> int:
        return len(self.close)


@dataclass
class Candidate:
    support: float
    resistance: float
    tolerance: float
    reset: float
    support_touches: np.ndarray
    resistance_touches: np.ndarray

    @property
    def first(self) -> int:
        return int(min(self.support_touches[0], self.resistance_touches[0]))

    @property
    def last(self) -> int:
        return int(max(self.support_touches[-1], self.resistance_touches[-1]))


def prepare(df: pd.DataFrame, settings: Settings) -> Prepared:
    high = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    close = df["close"].to_numpy(dtype=float)
    k = settings.swing_strength
    return Prepared(
        dates=df["date"].dt.strftime("%Y-%m-%d").to_numpy(),
        open=df["open"].to_numpy(dtype=float),
        high=high,
        low=low,
        close=close,
        dividends=df["dividends"].to_numpy(dtype=float),
        atr=atr(high, low, close, settings.atr_period),
        trend=trend_state(close),
        low_pivots=swing_points(low, k, "low"),
        high_pivots=swing_points(high, k, "high"),
    )


def _horizon_bounds(horizon: str, settings: Settings) -> tuple[int, int]:
    """(minimum span between first and last confirming touch, lookback window)."""
    if horizon == "short":
        return settings.min_span_days, SHORT_MAX_SPAN
    if horizon == "long":
        return LONG_MIN_SPAN, LONG_MAX_SPAN
    raise ValueError(horizon)


def _clusters(idx: np.ndarray, prices: np.ndarray, tol: float, m: int, prefer_low: bool):
    """Candidate flat levels: groups of at least m pivots within tol of their median."""
    near = np.abs(prices[:, None] - prices[None, :]) <= tol
    seen = set()
    out = []
    for i in np.flatnonzero(near.sum(axis=1) >= m):
        level = float(np.median(prices[near[i]]))
        members = np.flatnonzero(np.abs(prices - level) <= tol)
        key = tuple(members)
        if len(members) < m or key in seen:
            continue
        seen.add(key)
        out.append((level, idx[members]))
    # Most touches first; then the more extreme level (lower support, higher resistance)
    out.sort(key=lambda c: (-len(c[1]), c[0] if prefer_low else -c[0]))
    return out[:MAX_CANDIDATES_PER_SIDE]


def _distinct_touches(members: np.ndarray, prep: Prepared, level: float, reset: float, side: str) -> np.ndarray:
    """Keep touches separated by a move of at least `reset` away from the level."""
    kept = [int(members[0])]
    for j in members[1:]:
        prev = kept[-1]
        if side == "support":
            moved = prep.high[prev:j + 1].max() >= level + reset
        else:
            moved = prep.low[prev:j + 1].min() <= level - reset
        if moved:
            kept.append(int(j))
    return np.asarray(kept, dtype=np.int64)


def _effective_dividend(div: np.ndarray, t: np.ndarray | int):
    """Dividend excusing day t: paid on t (ex-date) or on the trading day before."""
    prev = np.where(np.asarray(t) > 0, div[np.maximum(np.asarray(t) - 1, 0)], 0.0)
    return np.where(div[t] > 0, div[t], prev)


def _beyond_band(prep: Prepared, idx: np.ndarray, S: float, R: float, tol: float):
    """Masks of closes below and above the band; an ex-dividend drop within the
    dividend is excused (returned as the third mask)."""
    close = prep.close[idx]
    down_excess = (S - tol) - close
    dividend = _effective_dividend(prep.dividends, idx)
    excused = (down_excess > 0) & (dividend > 0) & (down_excess <= dividend)
    return (down_excess > 0) & ~excused, close > R + tol, excused


def _longest_run(mask: np.ndarray) -> int:
    if not mask.any():
        return 0
    padded = np.r_[False, mask, False].astype(np.int8)
    edges = np.flatnonzero(np.diff(padded))
    return int((edges[1::2] - edges[::2]).max())


def _alternating_visits(s_touch: np.ndarray, r_touch: np.ndarray) -> tuple[int, int]:
    """Count visits to each level, merging consecutive touches of the same level.

    A range must bounce between its levels, so support touches only count as
    separate visits when price went to resistance in between (and vice versa).
    """
    sides = np.r_[np.zeros(len(s_touch), dtype=np.int8), np.ones(len(r_touch), dtype=np.int8)]
    order = np.argsort(np.r_[s_touch, r_touch], kind="stable")
    seq = sides[order]
    starts = np.r_[True, seq[1:] != seq[:-1]]
    visits = seq[starts]
    return int(np.count_nonzero(visits == 0)), int(np.count_nonzero(visits == 1))


def find_candidate(prep: Prepared, settings: Settings, d: int, search_start: int, horizon: str) -> Candidate | None:
    """The best range satisfying the Strict rules on day d using only data up to d."""
    a = prep.atr[d]
    if not np.isfinite(a) or a <= 0:
        return None
    k, m = settings.swing_strength, settings.min_touches
    min_span, lookback = _horizon_bounds(horizon, settings)
    lo = max(search_start, d - lookback)
    hi = d - k  # pivots at bars <= d - k are known on day d
    if hi - lo < min_span:
        return None
    lows = prep.low_pivots[np.searchsorted(prep.low_pivots, lo):np.searchsorted(prep.low_pivots, hi, side="right")]
    highs = prep.high_pivots[np.searchsorted(prep.high_pivots, lo):np.searchsorted(prep.high_pivots, hi, side="right")]
    if len(lows) < m or len(highs) < m:
        return None

    tol = settings.tolerance_atr * a
    reset = settings.reset_atr * a
    min_width = settings.min_width_atr * a
    supports = _clusters(lows, prep.low[lows], tol, m, prefer_low=True)
    if not supports:
        return None
    resistances = _clusters(highs, prep.high[highs], tol, m, prefer_low=False)

    best, best_key = None, None
    close_d = prep.close[d]
    for s_level, s_members in supports:
        s_touch = None
        for r_level, r_members in resistances:
            if r_level - s_level < min_width:
                continue
            band_lo, band_hi = s_level - tol, r_level + tol
            if not band_lo <= close_d <= band_hi:
                continue
            if s_touch is None:
                s_touch = _distinct_touches(s_members, prep, s_level, reset, "support")
            if len(s_touch) < m:
                break
            r_touch = _distinct_touches(r_members, prep, r_level, reset, "resistance")
            if len(r_touch) < m:
                continue
            if min(_alternating_visits(s_touch, r_touch)) < m:
                continue
            first = min(s_touch[0], r_touch[0])
            span = max(s_touch[-1], r_touch[-1]) - first
            if span < min_span:
                continue
            seg = prep.close[first:d + 1]
            inside = np.count_nonzero((seg >= band_lo) & (seg <= band_hi)) / len(seg)
            if inside < settings.min_inside_share:
                continue
            # A range that already broke out after its last touch is not confirmed
            since_last = np.arange(max(s_touch[-1], r_touch[-1]) + 1, d + 1)
            down, up, _ = _beyond_band(prep, since_last, s_level, r_level, tol)
            if max(_longest_run(down), _longest_run(up)) >= settings.breakout_closes:
                continue
            key = (len(s_touch) + len(r_touch), span, -first)
            if best_key is None or key > best_key:
                best_key = key
                best = Candidate(s_level, r_level, tol, reset, s_touch, r_touch)
    return best


def track(prep: Prepared, settings: Settings, cand: Candidate, conf: int) -> dict:
    """Score a confirmed range on the bars after its confirmation day."""
    S, R, tol, reset = cand.support, cand.resistance, cand.tolerance, cand.reset
    hi, lo, close = prep.high, prep.low, prep.close

    # A side is armed once a close has moved clear of its touch zone by the
    # reset distance since its last touch. Moves away are judged on closes: the
    # close is the last price of the bar, so it comes after that bar's low or high.
    sup_clear, res_clear = S + tol + reset, R - tol - reset
    sup_state = "armed" if close[cand.support_touches[-1]:conf + 1].max() >= sup_clear else "waiting"
    res_state = "armed" if close[cand.resistance_touches[-1]:conf + 1].min() <= res_clear else "waiting"
    holds = fails = 0
    beyond_down = beyond_up = 0
    sup_tests, res_tests, excused = [], [], []
    status, end = "open", None

    for t in range(conf + 1, prep.n):
        # Resolve tests started on earlier bars, or re-arm a side, when a close
        # moves away from the level; that bar cannot also start a new test.
        sup_moved = sup_state != "armed" and close[t] >= sup_clear
        if sup_moved:
            holds += sup_state == "testing"
            sup_state = "armed"
        res_moved = res_state != "armed" and close[t] <= res_clear
        if res_moved:
            holds += res_state == "testing"
            res_state = "armed"

        # Breakouts on closes; ex-dividend day and the next day are excused
        down, up, is_excused = (bool(m[0]) for m in _beyond_band(prep, np.array([t]), S, R, tol))
        if is_excused:
            excused.append(t)
        beyond_down = beyond_down + 1 if down else 0
        beyond_up = beyond_up + 1 if up else 0
        if beyond_down >= settings.breakout_closes:
            fails += 1
            status, end = "broken_down", t
            break
        if beyond_up >= settings.breakout_closes:
            fails += 1
            status, end = "broken_up", t
            break

        # New tests start when price returns to within tolerance of a level
        if sup_state == "armed" and not sup_moved and lo[t] <= S + tol:
            sup_state = "testing"
            sup_tests.append(t)
        if res_state == "armed" and not res_moved and hi[t] >= R - tol:
            res_state = "testing"
            res_tests.append(t)

    tests = holds + fails
    last = end if end is not None else prep.n - 1
    return {
        "tests": tests,
        "holds": holds,
        "hold_rate": holds / tests if tests else np.nan,
        "status": status,
        "end_index": end,
        "last_index": last,
        "support_tests": sup_tests,
        "resistance_tests": res_tests,
        "excused": excused,
    }


def _dates(prep: Prepared, idx) -> str:
    return ";".join(prep.dates[int(i)] for i in idx)


def _record(prep: Prepared, cand: Candidate, conf: int, out: dict, horizon: str, number: int) -> dict:
    life = prep.trend[cand.first:out["last_index"] + 1]
    shares = {f"share_{name}": float(np.mean(life == code)) for code, name in TREND_NAMES.items()}
    end = out["end_index"]
    return {
        "horizon": horizon,
        "range_no": number,
        "support": cand.support,
        "resistance": cand.resistance,
        "tolerance": cand.tolerance,
        "width_pct": (cand.resistance - cand.support) / cand.support,
        "first_touch_date": prep.dates[cand.first],
        "last_touch_date": prep.dates[cand.last],
        "confirmation_date": prep.dates[conf],
        "support_touches": len(cand.support_touches),
        "resistance_touches": len(cand.resistance_touches),
        "support_touch_dates": _dates(prep, cand.support_touches),
        "resistance_touch_dates": _dates(prep, cand.resistance_touches),
        "trend_at_confirmation": TREND_NAMES[int(prep.trend[conf])],
        **shares,
        "tests": out["tests"],
        "holds": out["holds"],
        "hold_rate": out["hold_rate"],
        "status": out["status"],
        "breakout_direction": {"broken_up": "up", "broken_down": "down"}.get(out["status"], ""),
        "end_date": prep.dates[end] if end is not None else "",
        "active_days": out["last_index"] - conf + 1,
        "duration_days": out["last_index"] - cand.first + 1,
        "support_test_dates": _dates(prep, out["support_tests"]),
        "resistance_test_dates": _dates(prep, out["resistance_tests"]),
        "excused_exdiv_dates": _dates(prep, out["excused"]),
    }


def detect(prep: Prepared, settings: Settings, horizon: str) -> list[dict]:
    """All ranges for one horizon, found strictly walk-forward."""
    ranges: list[dict] = []
    search_start, d = 0, 0
    while d < prep.n:
        cand = find_candidate(prep, settings, d, search_start, horizon)
        if cand is None:
            d += 1
            continue
        out = track(prep, settings, cand, d)
        ranges.append(_record(prep, cand, d, out, horizon, len(ranges) + 1))
        if out["end_index"] is None:
            break
        search_start = d = out["end_index"] + 1
    return ranges


def analyse(df: pd.DataFrame, settings: Settings) -> list[dict]:
    """Ranges for both horizons from cleaned daily bars."""
    prep = prepare(df, settings)
    return [r for h in HORIZONS for r in detect(prep, settings, h)]


__all__ = [
    "HORIZONS", "Prepared", "Candidate", "prepare", "find_candidate", "track", "detect", "analyse",
    "UNLABELLED",
]
