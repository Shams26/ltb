from datetime import datetime, timezone
from decimal import Decimal

import pytest
from pydantic import SecretStr

from app.config import Settings
from app.database.models import Base
from app.market.candles import Candle


def test_settings_default_to_paper_and_bound_risk() -> None:
    cfg = Settings(_env_file=None)
    assert cfg.trading_mode == "paper"
    assert cfg.live_trading_enabled is False
    assert cfg.max_open_positions == 2
    assert cfg.max_risk_per_trade == Decimal("0.01")
    assert cfg.min_setup_quality == 80


def test_postgres_url_gets_async_driver() -> None:
    cfg = Settings(_env_file=None, database_url=SecretStr("postgresql://user:pass@db.example/postgres"))
    assert cfg.database_url.get_secret_value().startswith("postgresql+asyncpg://")


def test_supabase_project_url_cannot_be_used_as_database_url() -> None:
    cfg = Settings(_env_file=None, database_url=SecretStr("https://example.supabase.co"))
    assert not cfg.database_configured


def test_candle_requires_supported_timeframe_and_aware_timestamp() -> None:
    fields = dict(
        exchange="kraken", symbol="BTC/USD", timeframe="1m",
        open_time=datetime.now(timezone.utc), open=Decimal("1"), high=Decimal("2"),
        low=Decimal("1"), close=Decimal("2"), volume=Decimal("1"), is_final=True,
    )
    assert Candle(**fields).timeframe == "1m"
    with pytest.raises(ValueError, match="Only 1m and 5m"):
        Candle(**{**fields, "timeframe": "15m"})
    with pytest.raises(ValueError, match="timezone-aware"):
        Candle(**{**fields, "open_time": datetime.now()})


def test_schema_includes_foundation_tables() -> None:
    assert {"app_settings", "exchange_configs", "trading_pairs", "market_candles", "strategy_signals", "trades", "risk_events", "system_events"}.issubset(Base.metadata.tables)
