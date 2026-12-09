"""Read-only Kraken Spot market data using REST warm-up and WebSocket v2 OHLC."""

import asyncio
import json
import random
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import AsyncIterator

import httpx
import structlog
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, WebSocketException

from app.exchange.base import MarketDataExchange
from app.market.candles import Candle

LOG = structlog.get_logger(__name__)
REST_URL = "https://api.kraken.com/0/public/OHLC"
WS_URL = "wss://ws.kraken.com/v2"
INTERVALS = {"1m": 1, "5m": 5}


def _timeframe(timeframe: str) -> int:
    if timeframe not in INTERVALS:
        raise ValueError("Kraken strategy data is restricted to 1m and 5m")
    return INTERVALS[timeframe]


def _parse_ws_candle(row: dict, timeframe: str) -> Candle:
    """Normalize one Kraken WebSocket OHLC row to the common model."""
    try:
        stamp = datetime.fromisoformat(row["interval_begin"].replace("Z", "+00:00"))
        return Candle(
            exchange="kraken", symbol=row["symbol"], timeframe=timeframe,
            open_time=stamp.astimezone(timezone.utc), open=Decimal(str(row["open"])),
            high=Decimal(str(row["high"])), low=Decimal(str(row["low"])),
            close=Decimal(str(row["close"])), volume=Decimal(str(row["volume"])), is_final=False,
        )
    except (KeyError, ValueError, InvalidOperation) as exc:
        raise ValueError("Malformed Kraken OHLC message") from exc


class KrakenMarketData(MarketDataExchange):
    """Kraken Spot market data adapter; this class has no order methods."""

    def __init__(self, *, rest_timeout: float = 10, heartbeat_timeout: float = 40,
                 reconnect_max_delay: float = 30) -> None:
        self._http = httpx.AsyncClient(timeout=rest_timeout)
        self.heartbeat_timeout = heartbeat_timeout
        self.reconnect_max_delay = reconnect_max_delay

    async def close(self) -> None:
        await self._http.aclose()

    async def fetch_recent_candles(self, symbol: str, timeframe: str, limit: int = 200) -> list[Candle]:
        """Fetch REST warm-up history; discard Kraken's currently-forming final row."""
        interval = _timeframe(timeframe)
        if not 1 <= limit <= 720:
            raise ValueError("Kraken OHLC history limit must be between 1 and 720")
        response = await self._http.get(REST_URL, params={"pair": symbol, "interval": interval})
        response.raise_for_status()
        payload = response.json()
        if payload.get("error"):
            raise RuntimeError(f"Kraken OHLC error: {payload['error']}")
        result = payload.get("result", {})
        pair_key = next((key for key in result if key != "last"), None)
        if pair_key is None:
            raise RuntimeError("Kraken OHLC response contained no pair data")
        rows = result[pair_key]
        completed = rows[:-1]  # REST endpoint always includes the current, incomplete candle
        candles = [self._parse_rest_candle(symbol, timeframe, row) for row in completed[-limit:]]
        return candles

    @staticmethod
    def _parse_rest_candle(symbol: str, timeframe: str, row: list) -> Candle:
        try:
            return Candle("kraken", symbol, timeframe, datetime.fromtimestamp(float(row[0]), timezone.utc),
                          Decimal(str(row[1])), Decimal(str(row[2])), Decimal(str(row[3])),
                          Decimal(str(row[4])), Decimal(str(row[6])), True)
        except (IndexError, TypeError, ValueError, InvalidOperation) as exc:
            raise ValueError("Malformed Kraken REST OHLC row") from exc

    async def stream_candles(self, symbol: str, timeframe: str) -> AsyncIterator[Candle]:
        """Stream finalized candles with bounded exponential reconnection backoff."""
        interval = _timeframe(timeframe)
        delay = 1.0
        while True:
            pending: Candle | None = None
            try:
                async with connect(WS_URL, ping_interval=20, ping_timeout=self.heartbeat_timeout,
                                   close_timeout=5, max_queue=64) as websocket:
                    request = {"method": "subscribe", "params": {"channel": "ohlc", "symbol": [symbol],
                               "interval": interval, "snapshot": True}, "req_id": 1}
                    await websocket.send(json.dumps(request))
                    LOG.info("kraken_market_data_connected", symbol=symbol, timeframe=timeframe)
                    delay = 1.0
                    while True:
                        raw = await asyncio.wait_for(websocket.recv(), timeout=self.heartbeat_timeout)
                        message = json.loads(raw)
                        if isinstance(message, dict) and message.get("channel") == "ohlc":
                            if message.get("type") == "error" or message.get("success") is False:
                                raise RuntimeError("Kraken rejected OHLC subscription")
                            for row in message.get("data", []):
                                candle = _parse_ws_candle(row, timeframe)
                                if pending is None:
                                    pending = candle
                                elif candle.open_time > pending.open_time:
                                    yield Candle(pending.exchange, pending.symbol, pending.timeframe,
                                                 pending.open_time, pending.open, pending.high, pending.low,
                                                 pending.close, pending.volume, True)
                                    pending = candle
                                elif candle.open_time == pending.open_time:
                                    pending = candle
            except asyncio.CancelledError:
                raise
            except (TimeoutError, ConnectionClosed, OSError, WebSocketException, json.JSONDecodeError, RuntimeError, ValueError) as exc:
                LOG.warning("kraken_market_data_reconnecting", symbol=symbol, timeframe=timeframe,
                            error_type=type(exc).__name__, retry_seconds=round(delay, 2))
                await asyncio.sleep(delay + random.uniform(0, delay * 0.1))
                delay = min(delay * 2, self.reconnect_max_delay)

