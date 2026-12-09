"""Shared strategy signal contract and closed-candle helpers."""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Protocol

import pandas as pd

from app.intelligence.confidence_engine import ConfidenceEngine


@dataclass(frozen=True, slots=True)
class StrategySignal:
    """A strategy candidate; it is not an order and cannot bypass global risk checks."""
    strategy: str
    symbol: str
    direction: str
    timeframe: str
    setup_quality: int
    reference_price: Decimal
    entry_timing: str
    stop_price: Decimal | None
    target_price: Decimal | None
    factors: dict[str, float] = field(default_factory=dict)
    details: dict[str, object] = field(default_factory=dict)


class Strategy(Protocol):
    name: str

    def evaluate(self, symbol: str, candles: pd.DataFrame, **context: object) -> StrategySignal | None: ...


def closed_candles(candles: pd.DataFrame, timeframe: str) -> pd.DataFrame:
    """Validate timeframe and use only completed candles when finality is supplied."""
    if timeframe not in {"1m", "5m"}:
        raise ValueError("Strategy calculations are restricted to 1m and 5m")
    required = {"open", "high", "low", "close", "volume"}
    if not required.issubset(candles.columns):
        raise ValueError(f"Missing OHLCV columns: {sorted(required - set(candles.columns))}")
    frame = candles.loc[candles["is_final"].astype(bool)].copy() if "is_final" in candles else candles.copy()
    return frame.reset_index(drop=True)


def candle_body_ratio(row: pd.Series) -> float:
    span = float(row.high) - float(row.low)
    return abs(float(row.close) - float(row.open)) / span if span > 0 else 0.0


def volume_ratio(frame: pd.DataFrame, index: int = -1, lookback: int = 20) -> float:
    if len(frame) < lookback + 1:
        return 0.0
    baseline = float(frame.volume.iloc[index - lookback:index].mean())
    return float(frame.volume.iloc[index]) / baseline if baseline > 0 else 0.0


def d(value: float) -> Decimal:
    return Decimal(str(round(float(value), 10)))


def score(engine: ConfidenceEngine, name: str, factors: dict[str, float]) -> int:
    return engine.score(name, factors)
