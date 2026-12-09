"""Build UTC 1m and 5m candles from individual exchange trade events."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.market.candles import Candle


@dataclass(frozen=True, slots=True)
class TradeTick:
    symbol: str
    timestamp: datetime
    price: Decimal
    quantity: Decimal


class CandleBuilder:
    """Aggregate ticks into completed candles, emitting only after interval close."""

    def __init__(self, exchange: str, timeframe: str) -> None:
        if timeframe not in {"1m", "5m"}:
            raise ValueError("Only 1m and 5m candle construction is supported")
        self.exchange = exchange
        self.timeframe = timeframe
        self._minutes = int(timeframe[:-1])
        self._current: dict[str, dict] = {}

    def add(self, tick: TradeTick) -> Candle | None:
        """Add a tick and return the prior candle only when the period advances."""
        if tick.timestamp.tzinfo is None:
            raise ValueError("tick timestamp must be timezone-aware")
        if tick.price <= 0 or tick.quantity <= 0:
            raise ValueError("tick price and quantity must be positive")
        timestamp = tick.timestamp.astimezone(timezone.utc)
        minute = (timestamp.minute // self._minutes) * self._minutes
        start = timestamp.replace(minute=minute, second=0, microsecond=0)
        current = self._current.get(tick.symbol)
        if current is None:
            self._current[tick.symbol] = self._new(tick, start)
            return None
        if start < current["open_time"]:
            return None  # late/out-of-order ticks never rewrite closed bars
        if start == current["open_time"]:
            current["high"] = max(current["high"], tick.price)
            current["low"] = min(current["low"], tick.price)
            current["close"] = tick.price
            current["volume"] += tick.quantity
            return None
        completed = Candle(
            exchange=self.exchange, symbol=tick.symbol, timeframe=self.timeframe,
            open_time=current["open_time"], open=current["open"], high=current["high"],
            low=current["low"], close=current["close"], volume=current["volume"], is_final=True,
        )
        self._current[tick.symbol] = self._new(tick, start)
        return completed

    def flush_if_stale(self, symbol: str, now: datetime, *, max_lateness: timedelta = timedelta(minutes=2)) -> Candle | None:
        """Flush a candle after the interval ended and the caller's grace elapsed."""
        if now.tzinfo is None:
            raise ValueError("now must be timezone-aware")
        current = self._current.get(symbol)
        if current is None or now.astimezone(timezone.utc) < current["open_time"] + timedelta(minutes=self._minutes) + max_lateness:
            return None
        del self._current[symbol]
        return Candle(exchange=self.exchange, symbol=symbol, timeframe=self.timeframe,
                      open_time=current["open_time"], open=current["open"], high=current["high"],
                      low=current["low"], close=current["close"], volume=current["volume"], is_final=True)

    @staticmethod
    def _new(tick: TradeTick, start: datetime) -> dict:
        return {"open_time": start, "open": tick.price, "high": tick.price, "low": tick.price,
                "close": tick.price, "volume": tick.quantity}
