"""Technical indicators used by routing; only closed candles are considered."""

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True, slots=True)
class IndicatorSnapshot:
    rsi_14: float
    bb_middle_20: float
    bb_upper_20: float
    bb_lower_20: float
    bb_width: float
    adx_14: float
    atr_14: float
    volume_sma_20: float
    volume_ratio: float


def _wilder_average(values: pd.Series, period: int) -> pd.Series:
    """Wilder smoothing, seeded from the first full simple average."""
    return values.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()


def calculate_indicators(candles: pd.DataFrame) -> pd.DataFrame:
    """Return a copy with RSI, Bollinger, ADX, ATR and volume context columns.

    Input must have numeric open/high/low/close/volume columns in chronological
    order. The caller must exclude unfinished candles to avoid look-ahead.
    """
    required = {"open", "high", "low", "close", "volume"}
    if not required.issubset(candles.columns):
        raise ValueError(f"Missing candle columns: {sorted(required - set(candles.columns))}")
    if len(candles) > 1 and not candles.index.is_monotonic_increasing:
        raise ValueError("Candles must be ordered chronologically")

    result = candles.copy()
    high, low, close = (pd.to_numeric(result[name], errors="raise").astype(float) for name in ("high", "low", "close"))
    volume = pd.to_numeric(result["volume"], errors="raise").astype(float)
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = _wilder_average(gain, 14)
    avg_loss = _wilder_average(loss, 14)
    rs = avg_gain / avg_loss.replace(0, np.nan)
    result["rsi_14"] = (100 - (100 / (1 + rs))).where(avg_loss.ne(0), 100.0)

    result["bb_middle_20"] = close.rolling(20, min_periods=20).mean()
    std = close.rolling(20, min_periods=20).std(ddof=0)
    result["bb_upper_20"] = result["bb_middle_20"] + 2 * std
    result["bb_lower_20"] = result["bb_middle_20"] - 2 * std
    result["bb_width"] = ((result["bb_upper_20"] - result["bb_lower_20"]) / result["bb_middle_20"].replace(0, np.nan))

    previous_close = close.shift(1)
    true_range = pd.concat([(high - low), (high - previous_close).abs(), (low - previous_close).abs()], axis=1).max(axis=1)
    result["atr_14"] = _wilder_average(true_range, 14)
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = up_move.where((up_move > down_move) & (up_move > 0), 0.0)
    minus_dm = down_move.where((down_move > up_move) & (down_move > 0), 0.0)
    plus_di = 100 * _wilder_average(plus_dm, 14) / result["atr_14"].replace(0, np.nan)
    minus_di = 100 * _wilder_average(minus_dm, 14) / result["atr_14"].replace(0, np.nan)
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    result["adx_14"] = _wilder_average(dx, 14)
    result["volume_sma_20"] = volume.rolling(20, min_periods=20).mean()
    result["volume_ratio"] = volume / result["volume_sma_20"].replace(0, np.nan)
    return result


def latest_snapshot(indicators: pd.DataFrame) -> IndicatorSnapshot:
    """Extract a strict, finite snapshot or fail closed if history is insufficient."""
    if indicators.empty:
        raise ValueError("Cannot create indicator snapshot from empty data")
    fields = IndicatorSnapshot.__dataclass_fields__.keys()
    row = indicators.iloc[-1]
    values = {name: float(row[name]) for name in fields}
    if not all(np.isfinite(value) for value in values.values()):
        raise ValueError("Insufficient or invalid candle history for indicators")
    return IndicatorSnapshot(**values)
