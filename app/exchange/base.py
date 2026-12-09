"""Exchange market-data abstraction, independent of a specific venue."""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator

from app.market.candles import Candle


class MarketDataExchange(ABC):
    """Read-only exchange boundary for market data."""

    @abstractmethod
    def stream_candles(self, symbol: str, timeframe: str) -> AsyncIterator[Candle]:
        """Yield normalized candles. Implementations must reconnect safely."""
        raise NotImplementedError

    @abstractmethod
    async def fetch_recent_candles(self, symbol: str, timeframe: str, limit: int) -> list[Candle]:
        """Fetch a bounded warm-up history over REST."""
        raise NotImplementedError
