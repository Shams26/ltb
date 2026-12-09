"""Initial PostgreSQL schema for settings and operational records."""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, Index, Integer, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Base metadata for SQLAlchemy models."""


class Timestamped:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class AppSetting(Timestamped, Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONB, nullable=False)


class ExchangeConfig(Timestamped, Base):
    __tablename__ = "exchange_configs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    exchange: Mapped[str] = mapped_column(String(40), nullable=False, default="kraken")
    mode: Mapped[str] = mapped_column(String(12), nullable=False, default="paper")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    settings: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class TradingPair(Timestamped, Base):
    __tablename__ = "trading_pairs"
    symbol: Mapped[str] = mapped_column(String(24), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    base_asset: Mapped[str] = mapped_column(String(12), nullable=False)
    quote_asset: Mapped[str] = mapped_column(String(12), nullable=False)


class MarketCandle(Base):
    __tablename__ = "market_candles"
    __table_args__ = (
        UniqueConstraint("exchange", "symbol", "timeframe", "open_time", name="uq_candle_identity"),
        Index("ix_candle_pair_time", "symbol", "timeframe", "open_time"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    exchange: Mapped[str] = mapped_column(String(40), nullable=False)
    symbol: Mapped[str] = mapped_column(String(24), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(2), nullable=False)
    open_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    open: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    high: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    low: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    close: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    volume: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False)
    is_final: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class IndicatorSnapshotRecord(Base):
    __tablename__ = "indicator_snapshots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(24), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(2), nullable=False)
    candle_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    indicators: Mapped[dict] = mapped_column(JSONB, nullable=False)


class MarketRegimeRecord(Base):
    __tablename__ = "market_regimes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(24), nullable=False)
    regime: Mapped[str] = mapped_column(String(16), nullable=False)
    direction: Mapped[str | None] = mapped_column(String(8))
    adx: Mapped[Decimal] = mapped_column(Numeric(10, 5), nullable=False)
    squeeze: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
class EventRecord(Timestamped, Base):
    """JSON-backed operational event; typed event families get dedicated tables in later migrations."""
    __tablename__ = "system_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    severity: Mapped[str] = mapped_column(String(12), nullable=False, default="info")
    message: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class StrategySignal(Base):
    __tablename__ = "strategy_signals"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    strategy: Mapped[str] = mapped_column(String(40), nullable=False)
    symbol: Mapped[str] = mapped_column(String(24), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(2), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    setup_quality: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    reasons: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Trade(Base):
    __tablename__ = "trades"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    mode: Mapped[str] = mapped_column(String(12), nullable=False, default="paper")
    strategy: Mapped[str] = mapped_column(String(40), nullable=False)
    symbol: Mapped[str] = mapped_column(String(24), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(2), nullable=False)
    entry_price: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    exit_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 10))
    quantity: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False)
    account_equity_at_entry: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    planned_risk: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    minimum_net_profit: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    setup_quality: Mapped[int] = mapped_column(Integer, nullable=False)
    estimated_fees: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False, default=0)
    estimated_slippage: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False, default=0)
    actual_fees: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    gross_pnl: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    exit_reason: Mapped[str | None] = mapped_column(Text)
    max_favourable_excursion: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    max_adverse_excursion: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    state: Mapped[str] = mapped_column(String(20), nullable=False, default="open")
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    net_pnl: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))


class RiskEvent(Base):
    __tablename__ = "risk_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    accepted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class StrategyPerformance(Base):
    __tablename__ = "strategy_performance"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    strategy: Mapped[str] = mapped_column(String(40), nullable=False)
    symbol: Mapped[str] = mapped_column(String(24), nullable=False)
    mode: Mapped[str] = mapped_column(String(12), nullable=False)
    trade_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    win_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    net_pnl: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Position(Base):
    __tablename__ = "positions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trade_id: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)
    mode: Mapped[str] = mapped_column(String(12), nullable=False)
    strategy: Mapped[str] = mapped_column(String(40), nullable=False)
    symbol: Mapped[str] = mapped_column(String(24), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False)
    entry_price: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    current_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 10))
    target_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 10))
    planned_risk: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    emergency_boundary: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    minimum_net_profit: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_order_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    exchange_order_id: Mapped[str | None] = mapped_column(String(64))
    mode: Mapped[str] = mapped_column(String(12), nullable=False)
    symbol: Mapped[str] = mapped_column(String(24), nullable=False)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    order_type: Mapped[str] = mapped_column(String(12), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False)
    filled_quantity: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=0)
    average_fill_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 10))
    fee: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class AccountBalance(Base):
    __tablename__ = "account_balances"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    mode: Mapped[str] = mapped_column(String(12), nullable=False)
    asset: Mapped[str] = mapped_column(String(12), nullable=False)
    total: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    available: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DailyPerformance(Base):
    __tablename__ = "daily_performance"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trading_date: Mapped[date] = mapped_column(Date, nullable=False, unique=True)
    mode: Mapped[str] = mapped_column(String(12), nullable=False, default="paper")
    starting_equity: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    ending_equity: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    net_pnl: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    trade_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_drawdown: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False, default=0)


class NewsBlackoutEvent(Base):
    __tablename__ = "news_blackout_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    source: Mapped[str] = mapped_column(String(48), nullable=False, default="manual")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
