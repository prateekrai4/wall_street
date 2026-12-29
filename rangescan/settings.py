"""Detection settings.

The Strict minimums (3 touches per side, 20 trading days) are fixed and can
only be raised. The other detection settings are named options; their
defaults come from the calibration study when it has been run, otherwise from
the provisional values below.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path

STRICT_MIN_TOUCHES = 3
STRICT_MIN_SPAN_DAYS = 20

# Horizon definitions: span (trading days) between the first and last
# confirming touch.
SHORT_MAX_SPAN = 120
LONG_MIN_SPAN = 250
LONG_MAX_SPAN = 750

# Named options that the calibration study tunes and the app exposes.
NAMED_OPTIONS = (
    "swing_strength",
    "tolerance_atr",
    "min_inside_share",
    "breakout_closes",
    "reset_atr",
    "min_width_atr",
)

# Strict minimums the app lets the user raise. Calibration does not tune them.
ADJUSTABLE_MINIMUMS = ("min_span_days",)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CALIBRATED_SETTINGS_PATH = PROJECT_ROOT / "results" / "calibration" / "chosen_settings.json"


@dataclass(frozen=True)
class Settings:
    # Named options (provisional defaults until calibrated)
    swing_strength: int = 3        # bars each side that make a swing high/low
    tolerance_atr: float = 0.5     # touch/breakout tolerance as a multiple of ATR14
    min_inside_share: float = 0.90  # share of closes that must stay inside the band
    breakout_closes: int = 2       # consecutive closes beyond a level that make a breakout (fixed rule, not calibrated)
    reset_atr: float = 1.0         # distance price must move away before a new touch/test counts
    min_width_atr: float = 3.0     # minimum range width as a multiple of ATR14
    # Fixed Strict minimums (may be raised, never lowered)
    min_touches: int = STRICT_MIN_TOUCHES
    min_span_days: int = STRICT_MIN_SPAN_DAYS
    atr_period: int = 14

    def __post_init__(self) -> None:
        validate(self)

    def named_options(self) -> dict:
        return {name: getattr(self, name) for name in NAMED_OPTIONS}

    def to_dict(self) -> dict:
        return asdict(self)


def validate(s: Settings) -> None:
    if s.min_touches < STRICT_MIN_TOUCHES:
        raise ValueError(
            f"min_touches must be at least {STRICT_MIN_TOUCHES} (Strict rule); got {s.min_touches}"
        )
    if s.min_span_days < STRICT_MIN_SPAN_DAYS:
        raise ValueError(
            f"min_span_days must be at least {STRICT_MIN_SPAN_DAYS} (Strict rule); got {s.min_span_days}"
        )
    if s.min_span_days > SHORT_MAX_SPAN:
        raise ValueError(f"min_span_days cannot exceed the short-horizon maximum of {SHORT_MAX_SPAN}")
    if not isinstance(s.swing_strength, int) or s.swing_strength < 1:
        raise ValueError("swing_strength must be a positive integer")
    if not isinstance(s.breakout_closes, int) or s.breakout_closes < 1:
        raise ValueError("breakout_closes must be a positive integer")
    if s.tolerance_atr <= 0 or s.reset_atr <= 0 or s.min_width_atr <= 0:
        raise ValueError("tolerance_atr, reset_atr and min_width_atr must be positive")
    if not 0 < s.min_inside_share <= 1:
        raise ValueError("min_inside_share must be in (0, 1]")
    if s.atr_period < 2:
        raise ValueError("atr_period must be at least 2")


def from_options(options: dict, base: Settings | None = None) -> Settings:
    """Build Settings from a dict, ignoring unknown keys."""
    base = base or Settings()
    known = {f.name for f in fields(Settings)}
    clean = {k: v for k, v in options.items() if k in known}
    for key in ("swing_strength", "breakout_closes", "min_touches", "min_span_days", "atr_period"):
        if key in clean:
            clean[key] = int(clean[key])
    return replace(base, **clean)


def load_defaults(path: Path | None = None) -> Settings:
    """Calibrated defaults when available, otherwise provisional defaults."""
    path = Path(path) if path is not None else CALIBRATED_SETTINGS_PATH
    if path.exists():
        payload = json.loads(path.read_text())
        return from_options(payload.get("settings", {}))
    return Settings()
