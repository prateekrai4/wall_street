"""Swing highs and lows, stamped with the day they become known."""

from __future__ import annotations

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view


def swing_points(values: np.ndarray, k: int, kind: str) -> np.ndarray:
    """Indices i where values[i] is the extreme of values[i-k : i+k+1].

    kind is "low" or "high". Ties go to the earliest bar in the window so a
    flat bottom yields one pivot. A pivot at i is only known on day i + k,
    and needs a full window, so the result never depends on bars after i + k.
    """
    n = len(values)
    if n < 2 * k + 1:
        return np.empty(0, dtype=np.int64)
    windows = sliding_window_view(values, 2 * k + 1)
    if kind == "low":
        pos = np.argmin(windows, axis=1)  # argmin returns the first occurrence
    elif kind == "high":
        pos = np.argmax(windows, axis=1)
    else:
        raise ValueError(kind)
    centre = np.flatnonzero(pos == k)
    return centre + k
