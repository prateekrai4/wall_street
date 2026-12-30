"""C-007: named options, defaults and the fixed Strict minimums."""

import json
from dataclasses import fields

import pytest

from rangescan.settings import (
    ADJUSTABLE_MINIMUMS, NAMED_OPTIONS, SHORT_MAX_SPAN, STRICT_MIN_SPAN_DAYS, STRICT_MIN_TOUCHES, Settings,
    from_options, load_defaults,
)


def test_provisional_defaults_load_when_not_calibrated(tmp_path):
    s = load_defaults(tmp_path / "missing.json")
    assert s == Settings()
    assert s.breakout_closes == 2
    assert s.min_touches == STRICT_MIN_TOUCHES == 3
    assert s.min_span_days == STRICT_MIN_SPAN_DAYS == 20


def test_every_named_option_is_exposed():
    names = {f.name for f in fields(Settings)}
    expected = {"swing_strength", "tolerance_atr", "min_inside_share", "breakout_closes", "reset_atr", "min_width_atr"}
    assert set(NAMED_OPTIONS) == expected
    assert expected <= names
    assert set(Settings().named_options()) == expected


def test_calibrated_defaults_are_loaded(tmp_path):
    path = tmp_path / "chosen_settings.json"
    path.write_text(json.dumps({"settings": {"swing_strength": 5, "tolerance_atr": 0.75}}))
    s = load_defaults(path)
    assert (s.swing_strength, s.tolerance_atr) == (5, 0.75)
    assert s.min_touches == 3


@pytest.mark.parametrize("kwargs", [{"min_touches": 2}, {"min_touches": 0}, {"min_span_days": 19}, {"min_span_days": 0}])
def test_strict_minimums_cannot_be_lowered(kwargs):
    with pytest.raises(ValueError):
        Settings(**kwargs)


def test_strict_minimums_can_be_raised():
    s = Settings(min_touches=4, min_span_days=60)
    assert (s.min_touches, s.min_span_days) == (4, 60)


def test_min_span_days_is_adjustable_but_not_a_calibrated_option():
    assert ADJUSTABLE_MINIMUMS == ("min_span_days",)
    assert not set(ADJUSTABLE_MINIMUMS) & set(NAMED_OPTIONS)
    assert from_options({"min_span_days": 30.0}).min_span_days == 30


def test_min_span_days_stays_within_the_short_horizon():
    assert Settings(min_span_days=SHORT_MAX_SPAN).min_span_days == SHORT_MAX_SPAN
    with pytest.raises(ValueError):
        Settings(min_span_days=SHORT_MAX_SPAN + 1)


@pytest.mark.parametrize("kwargs", [{"tolerance_atr": 0}, {"min_inside_share": 1.5}, {"breakout_closes": 0}])
def test_invalid_option_values_rejected(kwargs):
    with pytest.raises(ValueError):
        Settings(**kwargs)
