"""Chart helpers: the volume axis ceiling, compact numbers, click snapping, the marker read-out."""

import numpy as np
import pandas as pd
import pytest

from rangescan import chartdata


def _daily(n=60, volume=None, start="2024-01-01"):
    dates = pd.bdate_range(start, periods=n)
    volume = np.full(n, 1_000.0) if volume is None else np.asarray(volume, dtype=float)
    close = 10 + np.arange(n) * 0.1
    return pd.DataFrame({"date": dates, "start": dates, "end": dates, "open": close - 0.05, "high": close + 0.2,
                         "low": close - 0.2, "close": close, "volume": volume})


def test_cap_stops_just_above_the_typical_top_bars_when_one_day_dwarfs_the_rest():
    volume = np.r_[np.linspace(800, 1200, 99), 400_000.0]          # one 400x spike in 100 bars
    cap = chartdata.volume_cap(pd.Series(volume))
    assert cap == pytest.approx(np.quantile(volume, 0.98) * 1.2)
    assert 1_000 < cap < 5_000 and cap < volume.max()


def test_no_cap_when_nothing_reaches_it_or_when_asked_for_the_full_range():
    flat = pd.Series(np.linspace(900, 1100, 100))
    assert chartdata.volume_cap(flat) is None                       # the biggest bar is under 1.2x the 98th percentile
    spiky = pd.Series(np.r_[np.linspace(800, 1200, 99), 400_000.0])
    assert chartdata.volume_cap(spiky, full=True) is None


def test_no_cap_with_too_few_bars_to_call_any_typical():
    assert chartdata.volume_cap(pd.Series([1.0] * 5 + [1_000_000.0])) is None
    assert chartdata.volume_cap(pd.Series([], dtype=float)) is None


def test_spike_labels_keep_apart_and_biggest_first():
    shown = _daily(300)
    shown["volume"] = 1_000.0
    for i, v in ((10, 5e6), (12, 4e6), (150, 3e6), (290, 2e6)):    # 10 and 12 sit next to each other
        shown.loc[i, "volume"] = v
    spikes = chartdata.volume_spikes(shown, cap=2_000.0)
    assert list(spikes["volume"]) == [5e6, 3e6, 2e6]                # the 4e6 bar is too close to the 5e6 one
    assert len(chartdata.volume_spikes(shown, cap=10e6)) == 0


def test_at_most_six_spikes_are_labelled():
    shown = _daily(600)
    shown["volume"] = 1_000.0
    for i in range(20, 600, 50):
        shown.loc[i, "volume"] = 1e6 + i
    assert len(chartdata.volume_spikes(shown, cap=2_000.0)) == chartdata.MAX_SPIKE_LABELS


@pytest.mark.parametrize("value,text", [(0, "0"), (999, "999"), (1234, "1.2k"), (367_715_840, "367.7M"),
                                         (2.5e9, "2.5B"), (-1_500_000, "-1.5M"), (float("nan"), "n/a")])
def test_compact_numbers(value, text):
    assert chartdata.compact_number(value) == text


def test_a_click_snaps_to_the_nearest_displayed_bar():
    dates = pd.Series(pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-05"]))
    assert chartdata.snap_to_bar(dates, "2024-01-03") == pd.Timestamp("2024-01-03")
    assert chartdata.snap_to_bar(dates, "2024-01-03 20:00") == pd.Timestamp("2024-01-03")   # 20h from the 3rd, 28h from the 5th
    assert chartdata.snap_to_bar(dates, "2024-01-04 06:00") == pd.Timestamp("2024-01-05")   # 30h from the 3rd, 18h from the 5th
    assert chartdata.snap_to_bar(dates, "2030-01-01") == pd.Timestamp("2024-01-05")


def test_marker_rows_read_each_marker_from_its_nearest_bar_in_date_order():
    shown = _daily(30)
    shown.loc[:, "volume"] = np.arange(30) * 100.0
    rsi = np.arange(30, dtype=float)
    rows = chartdata.marker_rows(shown, rsi, [shown["date"].iloc[20], shown["date"].iloc[5], shown["date"].iloc[5]])
    assert list(rows.columns) == ["date", "close", "volume", "rsi", "change", "days"]
    assert list(rows["date"]) == [shown["date"].iloc[5], shown["date"].iloc[5], shown["date"].iloc[20]]
    assert list(rows["volume"]) == [500.0, 500.0, 2000.0]
    assert list(rows["rsi"]) == [5.0, 5.0, 20.0]
    assert np.isnan(rows["change"].iloc[0]) and np.isnan(rows["days"].iloc[0])
    assert rows["change"].iloc[2] == pytest.approx(shown["close"].iloc[20] / shown["close"].iloc[5] - 1)
    assert rows["days"].iloc[2] == (shown["date"].iloc[20] - shown["date"].iloc[5]).days
    assert rows["change"].iloc[1] == 0 and rows["days"].iloc[1] == 0


def test_no_markers_gives_an_empty_table_with_the_columns():
    rows = chartdata.marker_rows(_daily(10), np.zeros(10), [])
    assert rows.empty and list(rows.columns) == chartdata.MARKER_COLUMNS


def test_visible_bars_keep_any_period_that_overlaps_the_window():
    weeks = pd.DataFrame({"start": pd.to_datetime(["2024-01-01", "2024-01-08", "2024-01-15"]),
                          "end": pd.to_datetime(["2024-01-07", "2024-01-14", "2024-01-21"])})
    weeks["date"] = weeks["start"] + (weeks["end"] - weeks["start"]) / 2
    assert len(chartdata.visible_bars(weeks, None)) == 3
    inside = chartdata.visible_bars(weeks, ("2024-01-10", "2024-01-16"))
    assert list(inside["start"]) == list(pd.to_datetime(["2024-01-08", "2024-01-15"]))   # a partly covered week counts
    assert chartdata.visible_bars(weeks, ("2025-01-01", "2025-02-01")).empty


def test_price_axis_fits_the_visible_range_with_padding():
    bars = pd.DataFrame({"low": [9.0, 8.0], "high": [11.0, 12.0]})
    assert chartdata.price_axis(bars) == pytest.approx([8.0 - 0.2, 12.0 + 0.2])
    assert chartdata.price_axis(bars.iloc[0:0]) is None
    flat = pd.DataFrame({"low": [5.0], "high": [5.0]})
    low, high = chartdata.price_axis(flat)
    assert low < 5.0 < high
