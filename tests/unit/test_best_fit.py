"""Best-fit trend lines: the gradient over the last 6 or 12 months sets the trend label,
and its size (a percentile of the stocks trending the same way) grades it."""

import numpy as np
import pytest

from rangescan.indicators import (
    TREND_FLAT_BAND, TREND_TIER_QUANTILES, TREND_TIERS, TREND_WINDOWS, best_fit, fit_change, magnitude_cuts,
    trend_label,
)

WINDOW = 126
CHANGES = np.array([0.06, 0.08, 0.10, 0.20, 0.30, 0.50, -0.06, -0.20, -0.40, 0.01, np.nan])
# Closed-form percentiles of the up sizes (0.06 ... 0.50) and the down sizes (0.06, 0.20, 0.40)
UP_CUTS = (0.08 + (5 / 3 - 1) * 0.02, 0.20 + (10 / 3 - 3) * 0.10)
DOWN_CUTS = (0.06 + (2 / 3) * 0.14, 0.20 + (1 / 3) * 0.20)


def _line(mean: float, change: float, n: int = WINDOW) -> np.ndarray:
    """A straight line with the given average close whose fitted change over the window is `change` of that average."""
    slope = change * mean / (n - 1)
    return mean + slope * (np.arange(n) - (n - 1) / 2)


def test_windows_bands_and_tiers():
    assert TREND_WINDOWS == {"6 months": 126, "12 months": 250}
    assert TREND_FLAT_BAND == 0.05
    assert TREND_TIERS == ("slight", "moderate", "high")
    assert TREND_TIER_QUANTILES == pytest.approx((1 / 3, 2 / 3))


def test_best_fit_recovers_an_exact_line():
    close = 10.0 + 0.05 * np.arange(WINDOW)
    start, slope, change = best_fit(close, WINDOW)
    assert start == pytest.approx(10.0)
    assert slope == pytest.approx(0.05)
    assert change == pytest.approx(0.05 * (WINDOW - 1) / close.mean())
    assert fit_change(close, WINDOW) == pytest.approx(change)


def test_best_fit_uses_only_the_last_window_of_closes():
    recent = 20.0 - 0.02 * np.arange(WINDOW)
    wild_history = np.r_[np.linspace(1, 500, 300), recent]
    assert best_fit(wild_history, WINDOW) == pytest.approx(best_fit(recent, WINDOW))


def test_best_fit_needs_a_full_window():
    short = np.arange(WINDOW - 1, dtype=float) + 1
    assert best_fit(short, WINDOW) is None
    assert np.isnan(fit_change(short, WINDOW))
    assert best_fit(np.arange(WINDOW, dtype=float) + 1, WINDOW) is not None


def test_change_does_not_depend_on_the_price_level():
    for change in (0.2, 0.0, -0.2):
        base = fit_change(_line(25.0, change), WINDOW)
        assert base == pytest.approx(change)
        assert fit_change(_line(2.5, change), WINDOW) == pytest.approx(base)
        assert fit_change(_line(2500.0, change), WINDOW) == pytest.approx(base)


def test_six_and_twelve_month_changes_can_have_opposite_signs():
    # A year-long decline followed by a half-year recovery
    close = np.r_[np.linspace(30, 12, 124), np.linspace(12, 24, 126)]
    assert fit_change(close, TREND_WINDOWS["6 months"]) > TREND_FLAT_BAND
    assert fit_change(close, TREND_WINDOWS["12 months"]) < -TREND_FLAT_BAND


def test_cuts_are_percentiles_of_each_direction_separately():
    cuts = magnitude_cuts(CHANGES)
    assert cuts["up"] == pytest.approx(UP_CUTS)
    assert cuts["down"] == pytest.approx(DOWN_CUTS)


def test_sideways_and_missing_changes_take_no_part_in_the_cuts():
    cuts = magnitude_cuts(CHANGES)
    assert magnitude_cuts(np.r_[CHANGES, 0.0, 0.04, -0.04, np.nan]) == cuts
    assert magnitude_cuts(np.array([0.0, 0.02, -0.03, np.nan])) == {"up": (), "down": ()}


@pytest.mark.parametrize("change, label", [
    (0.07, "slight uptrend"), (0.15, "moderate uptrend"), (0.30, "high uptrend"),
    (-0.07, "slight downtrend"), (-0.20, "moderate downtrend"), (-0.50, "high downtrend"),
    (0.04, "sideways"), (0.0, "sideways"), (-0.049, "sideways"), (np.nan, "unlabelled"),
])
def test_label_by_direction_and_percentile_band(change, label):
    assert trend_label(change, magnitude_cuts(CHANGES)) == label


def test_up_and_down_are_graded_against_their_own_group():
    cuts = magnitude_cuts(CHANGES)
    # The same size is moderate among up moves but only slight among the bigger down moves
    assert trend_label(0.12, cuts) == "moderate uptrend"
    assert trend_label(-0.12, cuts) == "slight downtrend"


def test_a_change_on_a_cut_belongs_to_the_higher_band():
    cuts = magnitude_cuts(CHANGES)
    assert trend_label(cuts["up"][0], cuts) == "moderate uptrend"
    assert trend_label(cuts["up"][1], cuts) == "high uptrend"
    assert trend_label(-cuts["down"][1], cuts) == "high downtrend"


def test_flat_band_edge_is_a_trend():
    cuts = magnitude_cuts(CHANGES)
    assert trend_label(TREND_FLAT_BAND, cuts) == "slight uptrend"
    assert trend_label(-TREND_FLAT_BAND, cuts) == "slight downtrend"
    assert trend_label(TREND_FLAT_BAND - 1e-9, cuts) == "sideways"


def test_each_direction_splits_into_roughly_equal_thirds():
    changes = np.random.default_rng(11).normal(0.0, 0.3, 900)
    cuts = magnitude_cuts(changes)
    labels = [trend_label(c, cuts) for c in changes]
    for side in ("uptrend", "downtrend"):
        counts = [labels.count(f"{tier} {side}") for tier in TREND_TIERS]
        assert max(counts) - min(counts) <= 2, (side, counts)


def test_noise_around_a_flat_level_is_sideways():
    rng = np.random.default_rng(7)
    change = fit_change(10.0 + rng.normal(0, 0.15, 250), 250)
    assert trend_label(change, magnitude_cuts(CHANGES)) == "sideways"


def test_a_change_within_rounding_noise_of_a_cut_takes_the_higher_tier():
    # With 4 downtrend sizes the 1/3 and 2/3 cuts fall exactly on stocks' own values, which two
    # slope formulas can compute a few 1e-15 apart; neither may split the tie
    changes = np.array([-0.10, -0.20, -0.30, -0.40])
    cuts = magnitude_cuts(changes)
    on_cut = -cuts["down"][0]
    assert trend_label(on_cut + 3e-15, cuts) == trend_label(on_cut - 3e-15, cuts) == "moderate downtrend"
    assert trend_label(on_cut - 1e-6, cuts) == "moderate downtrend"   # a larger fall
    assert trend_label(on_cut + 1e-6, cuts) == "slight downtrend"      # a smaller fall
