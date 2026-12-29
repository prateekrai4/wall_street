"""Loading the universe and the downloaded daily prices (rangescan.download writes them)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from .settings import PROJECT_ROOT

DEFAULT_UNIVERSE = PROJECT_ROOT / "data" / "universe" / "asx300_composite.csv"
DEFAULT_PRICES_DIR = PROJECT_ROOT / "data" / "prices" / "yahoo_daily_5y"

PRICE_DECIMALS = 6
PRICE_DECIMAL_COLUMNS = ["open", "high", "low", "close", "dividends"]

PRICE_COLUMNS = {
    "Open": "open",
    "High": "high",
    "Low": "low",
    "Close": "close",
    "Volume": "volume",
    "Dividends": "dividends",
}


def load_universe(path: Path | str = DEFAULT_UNIVERSE) -> pd.DataFrame:
    """Universe rows with blank codes dropped and duplicate codes kept once."""
    # keep_default_na=False: "NAN" is a real ASX code (Nanosonics), not a missing value
    df = pd.read_csv(path, dtype={"asx_code": str}, keep_default_na=False)
    df["asx_code"] = df["asx_code"].str.strip().str.upper()
    df = df[df["asx_code"].ne("")]
    df = df.drop_duplicates(subset="asx_code", keep="first")
    return df.sort_values("asx_code").reset_index(drop=True)


def price_path(prices_dir: Path | str, code: str) -> Path:
    return Path(prices_dir) / f"{code}.csv"


def load_prices(prices_dir: Path | str, code: str) -> pd.DataFrame | None:
    """Daily bars (split-adjusted, not dividend-adjusted) or None if no file."""
    path = price_path(prices_dir, code)
    if not path.exists():
        return None
    raw = pd.read_csv(path, parse_dates=["Date"])
    missing = [c for c in PRICE_COLUMNS if c not in raw.columns]
    if missing:
        raise ValueError(f"{path} is missing columns {missing}")
    df = raw[["Date", *PRICE_COLUMNS]].rename(columns={"Date": "date", **PRICE_COLUMNS})
    df = df.dropna(subset=["open", "high", "low", "close"])
    df["volume"] = df["volume"].fillna(0)
    df["dividends"] = df["dividends"].fillna(0.0)
    # Yahoo values carry float32 noise (e.g. 5.230000019); round it away
    df[PRICE_DECIMAL_COLUMNS] = df[PRICE_DECIMAL_COLUMNS].round(PRICE_DECIMALS)
    df = df.drop_duplicates(subset="date", keep="last").sort_values("date")
    return df.reset_index(drop=True)
