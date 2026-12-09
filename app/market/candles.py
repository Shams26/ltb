"""Validated normalized OHLCV candle data."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class Candle:
    """One UTC OHLCV interval; only 1m and 5m are accepted by design."""
    exchange: str
    symbol: str
    timeframe: str
    open_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    is_final: bool

    def __post_init__(self) -> None:
        if self.timeframe not in {"1m", "5m"}:
            raise ValueError("Only 1m and 5m candles are supported")
        if self.open_time.tzinfo is None:
            raise ValueError("open_time must be timezone-aware (UTC)")
        if min(self.open, self.high, self.low, self.close) <= 0 or self.volume < 0:
            raise ValueError("OHLC prices must be positive and volume non-negative")
        if self.high < max(self.open, self.close, self.low) or self.low > min(self.open, self.close, self.high):
            raise ValueError("Invalid OHLC bounds")
