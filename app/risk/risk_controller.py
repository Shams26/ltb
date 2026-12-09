"""Single approval gate for every paper-trade candidate."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal

from app.config import settings
from app.strategies.base_strategy import StrategySignal
from app.risk.position_sizing import PositionSize, calculate_position_size


@dataclass(frozen=True, slots=True)
class MarketQuote:
    symbol: str
    bid: Decimal
    ask: Decimal
    captured_at: datetime
    depth_notional: Decimal


@dataclass(frozen=True, slots=True)
class OpenRisk:
    symbol: str
    direction: str
    planned_risk: Decimal
    notional: Decimal


@dataclass(frozen=True, slots=True)
class PortfolioState:
    equity: Decimal
    available_balance: Decimal
    open_positions: tuple[OpenRisk, ...] = ()
    pending_symbols: frozenset[str] = frozenset()
    daily_pnl: Decimal = Decimal("0")
    daily_drawdown: Decimal = Decimal("0")
    peak_equity_today: Decimal | None = None
    blackout_calendar_available: bool = True
    blackout_calendar_fresh: bool = True
    inside_news_blackout: bool = False
    strategy_recent_losses: int = 0
    last_loss_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class RiskConfig:
    max_positions: int = 2
    risk_per_trade: Decimal = Decimal("0.01")
    aggregate_risk_fraction: Decimal = Decimal("0.02")
    max_exposure_fraction: Decimal = Decimal("1.0")
    max_daily_loss_fraction: Decimal = Decimal("0.03")
    max_daily_drawdown_fraction: Decimal = Decimal("0.03")
    min_setup_quality: int = 80
    max_quote_age_seconds: int = 5
    max_spread_fraction: Decimal = Decimal("0.001")
    minimum_depth_multiplier: Decimal = Decimal("1.0")
    emergency_adverse_fraction: Decimal = Decimal("0.01")
    fee_rate_per_side: Decimal = Decimal("0.0026")
    slippage_rate_per_side: Decimal = Decimal("0.0005")
    news_filter_enabled: bool = False
    minimum_account_equity: Decimal = Decimal("70")
    minimum_standard_net_profit: Decimal = Decimal("2")
    minimum_ftf_net_profit: Decimal = Decimal("0.65")

    def __post_init__(self) -> None:
        if not 1 <= self.max_positions <= 2:
            raise ValueError("Global maximum open positions is two")
        if not 0 < self.risk_per_trade <= Decimal("0.01"):
            raise ValueError("Maximum planned risk per position is 1%")
        if not 0 < self.aggregate_risk_fraction <= Decimal("0.02"):
            raise ValueError("Aggregate risk ceiling must be between 0 and 2%")
        if not 0 <= self.min_setup_quality <= 100:
            raise ValueError("Setup-quality threshold must be between 0 and 100")
        if self.max_quote_age_seconds <= 0 or self.max_spread_fraction <= 0 or self.minimum_depth_multiplier < 1:
            raise ValueError("Quote freshness, spread and depth settings must be positive")
        if not 0 < self.max_exposure_fraction <= 1 or not 0 < self.max_daily_loss_fraction <= 1 or not 0 < self.max_daily_drawdown_fraction <= 1:
            raise ValueError("Exposure, daily loss and drawdown fractions must be in (0, 1]")
        if not 0 < self.emergency_adverse_fraction <= Decimal("0.25"):
            raise ValueError("Emergency adverse movement must be in (0, 25%]")
        if min(self.minimum_account_equity, self.minimum_standard_net_profit, self.minimum_ftf_net_profit) <= 0:
            raise ValueError("Minimum equity and net profit targets must be positive")


@dataclass(frozen=True, slots=True)
class RiskDecision:
    approved: bool
    reason: str
    quantity: Decimal | None = None
    notional: Decimal | None = None
    planned_risk: Decimal | None = None
    estimated_round_trip_cost: Decimal | None = None
    emergency_boundary_only: bool = False
    emergency_loss_limit: Decimal | None = None


class RiskController:
    """Apply centralized risk and market-safety filters before paper execution."""

    def __init__(self, config: RiskConfig | None = None) -> None:
        self.config = config or RiskConfig(
            minimum_account_equity=settings.minimum_managed_equity,
            minimum_standard_net_profit=settings.minimum_net_profit_other,
            minimum_ftf_net_profit=settings.minimum_net_profit_ftf_rftf,
        )

    def approve(self, signal: StrategySignal, quote: MarketQuote, state: PortfolioState, *,
                router_eligible: bool, mode: str = "paper", now: datetime | None = None) -> RiskDecision:
        now = now or datetime.now(timezone.utc)
        cfg = self.config
        def reject(reason: str) -> RiskDecision:
            return RiskDecision(False, reason)
        if mode != "paper":
            return reject("live_mode_disabled_in_phase_4")
        if not router_eligible:
            return reject("signal_router_rejected")
        if signal.symbol not in {"BTC/USD", "ETH/USD"} or quote.symbol != signal.symbol:
            return reject("unsupported_or_mismatched_pair")
        if signal.timeframe not in {"1m", "5m"}:
            return reject("unsupported_timeframe")
        if signal.strategy not in {"A", "B", "C", "D"} or signal.direction not in {"long", "short"}:
            return reject("unsupported_strategy_or_direction")
        if signal.setup_quality < cfg.min_setup_quality:
            return reject("below_setup_quality_threshold")
        if state.equity < cfg.minimum_account_equity:
            return reject("account_equity_below_minimum")
        if state.available_balance <= 0:
            return reject("non_positive_available_balance")
        if quote.captured_at.tzinfo is None or now.tzinfo is None:
            return reject("timezone_missing")
        age = (now - quote.captured_at).total_seconds()
        if age < -1 or age > cfg.max_quote_age_seconds:
            return reject("stale_or_future_market_data")
        if quote.bid <= 0 or quote.ask < quote.bid or quote.depth_notional <= 0:
            return reject("invalid_quote_or_depth")
        mid = (quote.bid + quote.ask) / 2
        if (quote.ask - quote.bid) / mid > cfg.max_spread_fraction:
            return reject("spread_limit_exceeded")
        if cfg.news_filter_enabled and (not state.blackout_calendar_available or not state.blackout_calendar_fresh):
            return reject("news_calendar_unavailable_or_stale")
        if cfg.news_filter_enabled and state.inside_news_blackout:
            return reject("news_blackout_active")
        if len(state.open_positions) >= cfg.max_positions:
            return reject("maximum_open_positions_reached")
        if signal.symbol in state.pending_symbols:
            return reject("duplicate_or_pending_order")
        if any(position.symbol == signal.symbol for position in state.open_positions):
            return reject("position_conflict_same_pair")
        if state.daily_pnl <= -(state.equity * cfg.max_daily_loss_fraction):
            return reject("daily_loss_limit_reached")
        if state.daily_drawdown >= state.equity * cfg.max_daily_drawdown_fraction:
            return reject("daily_drawdown_limit_reached")
        aggregate = sum((position.planned_risk for position in state.open_positions), Decimal("0"))
        new_risk = state.equity * cfg.risk_per_trade
        if aggregate + new_risk > state.equity * cfg.aggregate_risk_fraction:
            return reject("aggregate_portfolio_risk_limit_reached")

        entry = (quote.ask if signal.direction == "long" else quote.bid)
        if signal.strategy in {"A", "B"}:
            if signal.stop_price is None or signal.target_price is None:
                return reject("technical_stop_required_for_strategy")
            if ((signal.direction == "long" and signal.stop_price >= entry) or
                (signal.direction == "short" and signal.stop_price <= entry)):
                return reject("invalid_technical_stop_side")
        elif signal.stop_price is not None:
            return reject("ftf_rftf_must_not_use_technical_stop")
        if signal.strategy in {"C", "D"}:
            requested_target = signal.details.get("net_profit_target")
            try:
                if requested_target is None or Decimal(str(requested_target)) < cfg.minimum_ftf_net_profit:
                    return reject("below_minimum_net_profit_target")
            except Exception:
                return reject("invalid_net_profit_target")
        if signal.target_price is not None and ((signal.direction == "long" and signal.target_price <= entry) or
                                                (signal.direction == "short" and signal.target_price >= entry)):
            return reject("invalid_target_side")
        exposure = sum((position.notional for position in state.open_positions), Decimal("0"))
        exposure_room = min(state.equity * cfg.max_exposure_fraction - exposure, state.available_balance)
        if exposure_room <= 0:
            return reject("portfolio_exposure_or_balance_exhausted")
        try:
            size: PositionSize = calculate_position_size(
                equity=state.equity, entry_price=entry, risk_fraction=cfg.risk_per_trade,
                fee_rate_per_side=cfg.fee_rate_per_side, slippage_rate_per_side=cfg.slippage_rate_per_side,
                spread_fraction=(quote.ask - quote.bid) / mid,
                stop_price=signal.stop_price, emergency_adverse_fraction=cfg.emergency_adverse_fraction,
                exposure_room=exposure_room,
            )
        except ValueError:
            return reject("position_size_unavailable")
        if size.notional > quote.depth_notional / cfg.minimum_depth_multiplier:
            return reject("insufficient_market_depth")
        if signal.strategy in {"A", "B"}:
            distance = abs(signal.target_price - entry)
            estimated_cost = size.quantity * (entry + signal.target_price) * (cfg.fee_rate_per_side + cfg.slippage_rate_per_side)
            estimated_cost += size.quantity * Decimal("2") * (quote.ask - quote.bid)
            estimated_net_reward = size.quantity * distance - estimated_cost
            if estimated_net_reward < cfg.minimum_standard_net_profit:
                return reject("expected_net_reward_below_minimum")
        return RiskDecision(True, "approved_for_paper_execution", size.quantity, size.notional,
                            size.modeled_loss_at_boundary, size.estimated_round_trip_cost,
                            size.emergency_boundary_only, new_risk)
