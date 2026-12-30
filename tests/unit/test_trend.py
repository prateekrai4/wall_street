"""C-004: daily trend labels from the 20/50/200-day averages."""

import numpy as np

from rangescan.indicators import DOWNTREND, SIDEWAYS, UNLABELLED, UPTREND, trend_state


def test_rising_series_is_uptrend_once_200_days_exist():
    state = trend_state(np.linspace(10, 30, 260))
    assert (state[:199] == UNLABELLED).all()
    assert (state[199:] == UPTREND).all()


def test_falling_series_is_downtrend():
    state = trend_state(np.linspace(30, 10, 260))
    assert (state[:199] == UNLABELLED).all()
    assert (state[199:] == DOWNTREND).all()


def test_flat_series_is_sideways():
    state = trend_state(np.full(230, 12.5))
    assert (state[:199] == UNLABELLED).all()
    assert (state[199:] == SIDEWAYS).all()


def test_flat_then_rising_switches_on_first_rising_day():
    close = np.r_[np.full(200, 10.0), 10.0 + 0.1 * np.arange(1, 31)]
    state = trend_state(close)
    assert state[198] == UNLABELLED
    assert state[199] == SIDEWAYS
    assert (state[200:] == UPTREND).all()


def test_mixed_order_is_sideways():
    # Long rise then a sharp short drop: SMA20 < SMA200 < SMA50 is neither order
    close = np.r_[np.linspace(10, 30, 240), np.linspace(30, 12, 25)]
    state = trend_state(close)
    s20, s50, s200 = (np.convolve(close, np.ones(w) / w, mode="valid")[-1] for w in (20, 50, 200))
    assert not (s20 > s50 > s200) and not (s20 < s50 < s200)
    assert state[-1] == SIDEWAYS
