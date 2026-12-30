"""C-002: ranges confirmed before a cut-off do not depend on later prices.

Hygiene is applied to the full history first because reversing-spike repair
looks one bar ahead by design; the engine is then run on the full cleaned
history and on the same history truncated at each cut-off.
"""

import pandas as pd
import pytest

from rangescan import data, engine, hygiene
from rangescan.settings import load_defaults

from . import synthetic

IDENTITY = [
    "horizon", "range_no", "support", "resistance", "tolerance", "first_touch_date", "last_touch_date",
    "confirmation_date", "support_touch_dates", "resistance_touch_dates", "trend_at_confirmation",
]
REAL_STOCKS = ["CBA", "BHP", "TLS", "QBE", "A2M", "WOW", "ORG", "CTD", "NAB", "WES"]
MIN_REAL_WITH_RANGES = 5
REAL_CUTOFFS = ["2023-06-30", "2024-06-28", "2025-06-30", "2026-03-31"]


def _confirmed_before(ranges, cutoff: str):
    return [tuple(r[k] for k in IDENTITY) for r in ranges if r["confirmation_date"] < cutoff]


def _assert_identical(cleaned: pd.DataFrame, cutoffs, label: str):
    settings = load_defaults()
    full = engine.analyse(cleaned, settings)
    for cutoff in cutoffs:
        truncated = cleaned[cleaned["date"] < pd.Timestamp(cutoff)].reset_index(drop=True)
        part = engine.analyse(truncated, settings)
        assert _confirmed_before(part, cutoff) == _confirmed_before(full, cutoff), f"{label} cut at {cutoff}"


@pytest.mark.parametrize("seed", range(10))
def test_synthetic_ranges_identical_with_and_without_later_data(seed):
    for planted in (synthetic.ranging(seed), synthetic.trending(seed)):
        cleaned, _ = hygiene.clean(planted.df, "SYN")
        dates = cleaned["date"]
        cutoffs = [dates.iloc[i].strftime("%Y-%m-%d") for i in (120, 180, 240)]
        _assert_identical(cleaned, cutoffs, f"synthetic seed {seed}")


def test_real_stock_ranges_identical_with_and_without_later_data():
    with_ranges = 0
    for code in REAL_STOCKS:
        cleaned, _ = hygiene.clean(data.load_prices(data.DEFAULT_PRICES_DIR, code), code)
        with_ranges += bool(engine.analyse(cleaned, load_defaults()))
        _assert_identical(cleaned, REAL_CUTOFFS, code)
    assert with_ranges >= MIN_REAL_WITH_RANGES, f"only {with_ranges} real stocks had ranges"
