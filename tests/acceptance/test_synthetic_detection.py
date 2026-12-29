"""C-001: synthetic ranges are recovered, pure trends and suspensions are not ranges,
and no range is confirmed after it has already broken out."""

from dataclasses import replace

import pandas as pd

from rangescan import data, engine, hygiene
from rangescan.settings import load_defaults

from . import synthetic

N_SERIES = 100
REAL_SAMPLE = 40


def _ranges(df):
    cleaned, _ = hygiene.clean(df, "SYN")
    return engine.analyse(cleaned, load_defaults())


def _recovered(planted) -> bool:
    for r in _ranges(planted.df):
        tol = r["tolerance"]
        if abs(r["support"] - planted.support) <= tol and abs(r["resistance"] - planted.resistance) <= tol:
            return True
    return False


def test_planted_ranges_recovered_at_least_95_percent():
    hits = sum(_recovered(synthetic.ranging(seed)) for seed in range(N_SERIES))
    assert hits / N_SERIES >= 0.95, f"recovered {hits}/{N_SERIES}"


def test_pure_trends_rarely_confirm_a_range():
    false_positives = sum(bool(_ranges(synthetic.trending(seed).df)) for seed in range(N_SERIES))
    assert false_positives / N_SERIES <= 0.05, f"{false_positives}/{N_SERIES} trends confirmed a range"


def test_suspension_never_confirms_a_range():
    for seed in range(20):
        assert _ranges(synthetic.suspension(seed).df) == [], f"suspension seed {seed}"


def _breakout_run_before_confirmation(cleaned: pd.DataFrame, r: dict, needed: int) -> bool:
    """Independent check: `needed` consecutive closes beyond the band (one side)
    between the last confirming touch and confirmation; an ex-dividend drop
    no larger than the dividend (ex-date or the day after) does not count."""
    dates = cleaned["date"].dt.strftime("%Y-%m-%d").tolist()
    start, stop = dates.index(r["last_touch_date"]) + 1, dates.index(r["confirmation_date"])
    low_edge, high_edge = r["support"] - r["tolerance"], r["resistance"] + r["tolerance"]
    div = cleaned["dividends"].tolist()
    below = above = 0
    for i in range(start, stop + 1):
        close = cleaned["close"].iloc[i]
        dividend = div[i] if div[i] > 0 else (div[i - 1] if i > 0 else 0.0)
        drop = low_edge - close
        below = below + 1 if drop > 0 and not (dividend > 0 and drop <= dividend) else 0
        above = above + 1 if close > high_edge else 0
        if below >= needed or above >= needed:
            return True
    return False


def test_range_broken_after_last_touch_is_not_confirmed():
    """Insert two closes just below the band right after a range's last touch.

    Highs and lows (so the swing points) are left unchanged, but the closes also
    shift ATR and so the tolerance. Only cases where the same candidate is still
    found under a breakout rule the two closes cannot meet are used; under the
    real rule each of them must be rejected.
    """
    settings = load_defaults()
    lenient = replace(settings, breakout_closes=settings.breakout_closes + 3)
    usable = 0
    for seed in range(N_SERIES):
        cleaned, _ = hygiene.clean(synthetic.ranging(seed).df, "SYN")
        found = engine.analyse(cleaned, settings)
        if not found:
            continue
        r = found[0]
        dates = cleaned["date"].dt.strftime("%Y-%m-%d").tolist()
        conf, last = dates.index(r["confirmation_date"]), dates.index(r["last_touch_date"])
        if conf - last < 3:
            continue
        broken = cleaned.copy()
        broken_close = r["support"] - 3 * r["tolerance"]
        broken.loc[[last + 1, last + 2], "close"] = broken_close

        def candidate(df, s):
            return engine.find_candidate(engine.prepare(df, s), s, conf, 0, r["horizon"])

        base = candidate(broken, lenient)
        if base is None or base.last != last:
            continue   # the inserted closes changed the candidate itself; not a clean case
        if not broken_close < base.support - base.tolerance:
            continue   # the wider tolerance put the closes back inside the band; not a breakout
        usable += 1
        c = candidate(broken, settings)
        assert c is None or c.last != last, f"seed {seed} confirmed after a breakout"
    assert usable >= 5, f"only {usable} clean cases"


def test_no_confirmed_range_has_a_breakout_run_before_confirmation():
    settings = load_defaults()
    series = [hygiene.clean(synthetic.ranging(seed).df, "SYN")[0] for seed in range(30)]
    codes = [c for c in data.load_universe()["asx_code"] if data.price_path(data.DEFAULT_PRICES_DIR, c).exists()]
    for code in codes[:REAL_SAMPLE]:
        series.append(hygiene.clean(data.load_prices(data.DEFAULT_PRICES_DIR, code), code)[0])
    checked = 0
    for cleaned in series:
        for r in engine.analyse(cleaned, settings):
            assert not _breakout_run_before_confirmation(cleaned, r, settings.breakout_closes), r
            checked += 1
    assert checked >= 50


def test_min_span_days_sets_the_shortest_short_range():
    """Every short range's first and last touch are at least min_span_days apart."""
    for span in (20, 60):
        settings = replace(load_defaults(), min_span_days=span)
        checked = 0
        for seed in range(30):
            cleaned, _ = hygiene.clean(synthetic.ranging(seed).df, "SYN")
            dates = cleaned["date"].dt.strftime("%Y-%m-%d").tolist()
            for r in engine.analyse(cleaned, settings):
                if r["horizon"] != "short":
                    continue
                apart = dates.index(r["last_touch_date"]) - dates.index(r["first_touch_date"])
                assert apart >= span, f"seed {seed} span {span}: touches only {apart} days apart"
                checked += 1
        assert checked >= 10, f"only {checked} short ranges at min_span_days={span}"
