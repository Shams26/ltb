from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.exchange.kraken_client import KrakenMarketData, _parse_ws_candle, _timeframe
from app.market.candle_builder import CandleBuilder, TradeTick
from app.database.models import Base


def tick(minute: int, price: str, qty: str = "0.1") -> TradeTick:
    return TradeTick("BTC/USD", datetime(2026, 1, 1, 12, minute, tzinfo=timezone.utc), Decimal(price), Decimal(qty))


def test_candle_builder_aggregates_and_emits_only_after_interval_closes() -> None:
    builder = CandleBuilder("kraken", "1m")
    assert builder.add(tick(0, "100")) is None
    assert builder.add(tick(0, "102", "0.2")) is None
    closed = builder.add(tick(1, "99"))
    assert closed is not None
    assert (closed.open, closed.high, closed.low, closed.close, closed.volume) == tuple(map(Decimal, ["100", "102", "100", "102", "0.3"]))
    assert closed.is_final


def test_candle_builder_five_minute_alignment_and_late_tick() -> None:
    builder = CandleBuilder("kraken", "5m")
    builder.add(tick(7, "100"))
    assert builder.add(tick(1, "90")) is None
    closed = builder.add(tick(10, "101"))
    assert closed is not None and closed.open_time.minute == 5
    assert closed.close == Decimal("100")


def test_stale_candle_flush_requires_interval_and_grace() -> None:
    builder = CandleBuilder("kraken", "1m")
    start = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    builder.add(TradeTick("BTC/USD", start, Decimal("100"), Decimal("1")))
    assert builder.flush_if_stale("BTC/USD", start + timedelta(minutes=2, seconds=59)) is None
    candle = builder.flush_if_stale("BTC/USD", start + timedelta(minutes=3))
    assert candle is not None and candle.is_final


def test_kraken_ws_parser_and_timeframe_allowlist() -> None:
    candle = _parse_ws_candle({"symbol": "BTC/USD", "interval_begin": "2026-01-01T12:00:00Z",
                               "open": 100, "high": 103, "low": 99, "close": 102, "volume": 2.5}, "1m")
    assert candle.exchange == "kraken" and candle.open_time.tzinfo is not None
    assert candle.is_final is False  # the adapter finalizes only when the next interval arrives
    with pytest.raises(ValueError, match="restricted to 1m and 5m"):
        _timeframe("15m")


def test_rest_row_parser_normalizes_ohlcv() -> None:
    candle = KrakenMarketData._parse_rest_candle("BTC/USD", "5m", [1767268800, "100", "103", "99", "102", "101", "2.5", 7])
    assert candle.open == Decimal("100") and candle.volume == Decimal("2.5") and candle.is_final


def test_schema_declares_all_required_phase_one_tables() -> None:
    required = {
        "app_settings", "exchange_configs", "trading_pairs", "market_candles", "indicator_snapshots",
        "market_regimes", "strategy_signals", "strategy_performance", "positions", "trades", "orders",
        "account_balances", "daily_performance", "risk_events", "system_events", "news_blackout_events",
    }
    assert required.issubset(Base.metadata.tables)
