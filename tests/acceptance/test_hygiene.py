"""C-003: suspensions, inconsistent bars and reversing spikes."""

import numpy as np
import pandas as pd

from rangescan import data, hygiene, pipeline


def _bars(close, volume=None, high=None, low=None, dividends=None):
    close = np.asarray(close, dtype=float)
    n = len(close)
    return pd.DataFrame({
        "date": pd.bdate_range("2024-01-01", periods=n),
        "open": close.copy(),
        "high": close + 0.1 if high is None else np.asarray(high, dtype=float),
        "low": close - 0.1 if low is None else np.asarray(low, dtype=float),
        "close": close,
        "volume": np.full(n, 1000.0) if volume is None else np.asarray(volume, dtype=float),
        "dividends": np.zeros(n) if dividends is None else np.asarray(dividends, dtype=float),
    })


def test_zero_volume_run_removed_and_reported():
    volume = [1000] * 5 + [0] * 4 + [1000] * 3
    dividends = [0] * 6 + [0.25] + [0] * 5      # dividend falls inside the suspension
    df = _bars(np.full(12, 10.0), volume=volume, dividends=dividends)
    cleaned, issues = hygiene.clean(df, "TST")
    assert len(cleaned) == 8
    assert (cleaned["volume"] > 0).all()
    assert cleaned["dividends"].sum() == 0.25        # carried to the first bar after
    assert cleaned.loc[5, "dividends"] == 0.25
    [issue] = issues
    assert issue["issue"] == "zero_volume_run"
    assert issue["date"] == df["date"].iloc[5].strftime("%Y-%m-%d")
    assert issue["detail"].startswith("4 bar(s)")


def test_close_outside_high_low_is_clamped_and_reported():
    close = np.full(6, 10.0)
    high, low = close + 0.1, close - 0.1
    close[3] = 10.5                                  # above its own high
    df = _bars(close, high=high, low=low)
    cleaned, issues = hygiene.clean(df, "TST")
    assert cleaned.loc[3, "high"] == 10.5
    assert (cleaned["low"] <= cleaned[["open", "close"]].min(axis=1)).all()
    assert (cleaned["high"] >= cleaned[["open", "close"]].max(axis=1)).all()
    assert [i["issue"] for i in issues] == ["price_outside_high_low"]


def test_reversing_spike_removed_but_lasting_move_kept():
    spike = [10, 10, 10, 15, 10.2, 10, 10]           # +50% then back
    cleaned, issues = hygiene.clean(_bars(spike), "TST")
    assert len(cleaned) == 6 and 15 not in cleaned["close"].tolist()
    assert [i["issue"] for i in issues] == ["reversing_spike"]

    jump = [10, 10, 10, 15, 15.2, 15, 15]            # +50% that holds (e.g. takeover)
    cleaned, issues = hygiene.clean(_bars(jump), "TST")
    assert len(cleaned) == 7 and issues == []


def test_loaded_prices_have_at_most_six_decimals():
    for code in ("GPT", "CBA", "BHP", "MAH"):
        bars = data.load_prices(data.DEFAULT_PRICES_DIR, code)
        for col in ("open", "high", "low", "close", "dividends"):
            values = bars[col].to_numpy()
            assert np.allclose(values, np.round(values, 6), rtol=0, atol=1e-12), (code, col)


def test_real_run_reports_known_bad_bars_and_ctd_suspension():
    quality = pd.read_csv(pipeline.DEFAULT_OUT / "data_quality.csv", dtype={"asx_code": str}, keep_default_na=False)
    bad = quality[(quality["date"] == "2024-11-15") & (quality["issue"] == "price_outside_high_low")]
    assert bad["asx_code"].nunique() >= 15
    assert "CBA" in set(bad["asx_code"])
    ctd = quality[(quality["asx_code"] == "CTD") & (quality["issue"] == "zero_volume_run")]
    assert ctd["detail"].str.startswith("261 bar(s)").any()
