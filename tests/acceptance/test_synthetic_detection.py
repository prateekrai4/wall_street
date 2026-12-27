"""C-001: synthetic ranges are recovered, pure trends and suspensions are not ranges."""

from rangescan import engine, hygiene
from rangescan.settings import load_defaults

from . import synthetic

N_SERIES = 100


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
