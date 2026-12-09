"""Deterministic exits, break-even protection and emergency capital boundaries."""

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from app.execution.paper_engine import PaperPosition, PaperTradingEngine
from app.risk.risk_controller import MarketQuote


@dataclass(frozen=True, slots=True)
class ExitAction:
    close_position: bool
    reason: str
    stop_updated: Decimal | None = None
    warning: str | None = None


@dataclass(frozen=True, slots=True)
class ExitConfig:
    break_even_at_r: Decimal = Decimal("1")
    trailing_activation_r: Decimal = Decimal("1")
    trailing_distance_fraction: Decimal = Decimal("0.003")
    max_holding_seconds: int = 300
    max_quote_age_seconds: int = 5


class PositionExitManager:
    """Manage paper positions. Emergency loss thresholds are not execution guarantees."""

    def __init__(self, paper_engine: PaperTradingEngine, config: ExitConfig | None = None) -> None:
        self.paper_engine = paper_engine
        self.config = config or ExitConfig()

    def evaluate(self, position: PaperPosition, quote: MarketQuote, *, now: datetime | None = None) -> ExitAction:
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is None or quote.captured_at.tzinfo is None:
            return ExitAction(False, "data_invalid", warning="Exit monitoring requires timezone-aware timestamps")
        if quote.symbol != position.signal.symbol or quote.bid <= 0 or quote.ask < quote.bid:
            return ExitAction(False, "data_invalid", warning="Exit monitoring received an invalid or mismatched quote")
        age = (now.astimezone(timezone.utc) - quote.captured_at.astimezone(timezone.utc)).total_seconds()
        if age < -1 or age > self.config.max_quote_age_seconds:
            return ExitAction(False, "stale_market_data", warning="Position could not be safely repriced; emergency execution is not guaranteed")

        price = quote.bid if position.signal.direction == "long" else quote.ask
        if position.signal.direction == "long":
            position.best_favourable_price = max(position.best_favourable_price, price)
            position.worst_adverse_price = min(position.worst_adverse_price, price)
        else:
            position.best_favourable_price = min(position.best_favourable_price, price)
            position.worst_adverse_price = max(position.worst_adverse_price, price)
        net = self.paper_engine.unrealized_net(position, quote)

        # This is a best-effort boundary checked when market data arrives. Gaps,
        # connectivity failures and execution delay can produce larger losses.
        if net <= -position.emergency_loss_limit:
            return ExitAction(True, "emergency_capital_boundary", warning="Realized loss may exceed this boundary due to execution conditions")
        if position.target_net_profit is not None and net >= position.target_net_profit:
            return ExitAction(True, "net_profit_target")

        technical_target = position.signal.target_price
        if technical_target is not None:
            touched = ((position.signal.direction == "long" and price >= technical_target) or
                       (position.signal.direction == "short" and price <= technical_target))
            if touched and position.target_net_profit is None:
                return ExitAction(True, "strategy_target")

        active_stop = position.active_stop_price
        if active_stop is not None and ((position.signal.direction == "long" and price <= active_stop) or
                                        (position.signal.direction == "short" and price >= active_stop)):
            return ExitAction(True, "protective_stop")

        if position.planned_risk > 0 and net >= position.planned_risk and not position.break_even_armed and active_stop is not None:
            cost_buffer = Decimal("2") * (self.paper_engine.fee_rate + self.paper_engine.slippage_rate)
            if position.signal.direction == "long":
                position.active_stop_price = position.entry_price * (Decimal("1") + cost_buffer)
            else:
                position.active_stop_price = position.entry_price * (Decimal("1") - cost_buffer)
            position.break_even_armed = True
            return ExitAction(False, "break_even_armed", position.active_stop_price)

        if position.signal.strategy in {"C", "D"}:
            elapsed = (now.astimezone(timezone.utc) - position.entry_time).total_seconds()
            if elapsed >= self.config.max_holding_seconds:
                return ExitAction(True, "maximum_holding_time")
            if position.planned_risk > 0 and net >= position.planned_risk * self.config.trailing_activation_r:
                gap = position.best_favourable_price * self.config.trailing_distance_fraction
                if position.signal.direction == "long":
                    trail = position.best_favourable_price - gap
                    if active_stop is None or trail > active_stop:
                        position.active_stop_price = trail
                        return ExitAction(False, "trailing_profit_updated", trail)
                else:
                    trail = position.best_favourable_price + gap
                    if active_stop is None or trail < active_stop:
                        position.active_stop_price = trail
                        return ExitAction(False, "trailing_profit_updated", trail)
        return ExitAction(False, "hold")
