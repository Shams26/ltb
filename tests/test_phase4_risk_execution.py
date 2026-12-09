from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.execution.exit_manager import PositionExitManager
from app.execution.paper_engine import PaperTradingEngine
from app.execution.paper_service import PaperTradingService
from app.risk.position_sizing import calculate_position_size
from app.risk.risk_controller import (
    MarketQuote, OpenRisk, PortfolioState, RiskConfig, RiskController, RiskDecision,
)
from app.strategies.base_strategy import StrategySignal


NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def signal(strategy: str = "A", direction: str = "long", stop: str | None = "95",
           target: str | None = "120", score: int = 90, symbol: str = "BTC/USD") -> StrategySignal:
    return StrategySignal(strategy, symbol, direction, "1m", score, Decimal("100"),
                          "confirmation_close", Decimal(stop) if stop else None,
                          Decimal(target) if target else None,
                          details={"net_profit_target": .65} if strategy in {"C", "D"} else {})


def quote(symbol: str = "BTC/USD", bid: str = "99.99", ask: str = "100.01", depth: str = "100000",
          at: datetime = NOW) -> MarketQuote:
    return MarketQuote(symbol, Decimal(bid), Decimal(ask), at, Decimal(depth))


def portfolio(**kwargs) -> PortfolioState:
    values = dict(equity=Decimal("100"), available_balance=Decimal("100"))
    values.update(kwargs)
    return PortfolioState(**values)


def test_fee_and_slippage_aware_position_size_caps_at_one_percent() -> None:
    size = calculate_position_size(equity=Decimal("100"), entry_price=Decimal("100"),
                                   risk_fraction=Decimal(".01"), fee_rate_per_side=Decimal(".0026"),
                                   slippage_rate_per_side=Decimal(".0005"), stop_price=Decimal("95"))
    assert size.modeled_loss_at_boundary <= Decimal("1.00000001")
    assert size.estimated_round_trip_cost > 0
    assert not size.emergency_boundary_only


def test_no_technical_stop_size_uses_emergency_adverse_assumption() -> None:
    size = calculate_position_size(equity=Decimal("100"), entry_price=Decimal("100"),
                                   risk_fraction=Decimal(".01"), fee_rate_per_side=Decimal(".0026"),
                                   slippage_rate_per_side=Decimal(".0005"), stop_price=None)
    assert size.emergency_boundary_only
    assert size.modeled_loss_at_boundary <= Decimal("1.00000001")


def test_central_risk_controller_approves_only_routed_fresh_safe_paper_signal() -> None:
    controller = RiskController()
    allowed = controller.approve(signal(), quote(), portfolio(), router_eligible=True, now=NOW)
    assert allowed.approved and allowed.quantity is not None
    assert allowed.planned_risk <= Decimal("1.00000001")
    assert not controller.approve(signal(), quote(), portfolio(), router_eligible=False, now=NOW).approved
    assert controller.approve(signal(score=79), quote(), portfolio(), router_eligible=True, now=NOW).reason == "below_setup_quality_threshold"
    assert controller.approve(signal(), quote(at=NOW - timedelta(seconds=10)), portfolio(), router_eligible=True, now=NOW).reason == "stale_or_future_market_data"
    assert controller.approve(signal(), quote(bid="99", ask="101"), portfolio(), router_eligible=True, now=NOW).reason == "spread_limit_exceeded"


def test_risk_controller_enforces_position_aggregate_daily_and_news_limits() -> None:
    controller = RiskController()
    assert controller.approve(signal(), quote(), portfolio(open_positions=(OpenRisk("ETH/USD", "long", Decimal("1"), Decimal("10")),)), router_eligible=True, now=NOW).approved
    strict = RiskController(RiskConfig(aggregate_risk_fraction=Decimal(".01")))
    assert strict.approve(signal(), quote(), portfolio(open_positions=(OpenRisk("ETH/USD", "long", Decimal("1"), Decimal("10")),)), router_eligible=True, now=NOW).reason == "aggregate_portfolio_risk_limit_reached"
    assert controller.approve(signal(), quote(), portfolio(open_positions=(OpenRisk("BTC/USD", "short", Decimal("1"), Decimal("10")),)), router_eligible=True, now=NOW).reason == "position_conflict_same_pair"
    assert controller.approve(signal(), quote(), portfolio(daily_pnl=Decimal("-3")), router_eligible=True, now=NOW).reason == "daily_loss_limit_reached"
    news = RiskController(RiskConfig(news_filter_enabled=True))
    assert news.approve(signal(), quote(), portfolio(blackout_calendar_available=False), router_eligible=True, now=NOW).reason == "news_calendar_unavailable_or_stale"
    assert news.approve(signal(), quote(), portfolio(inside_news_blackout=True), router_eligible=True, now=NOW).reason == "news_blackout_active"


def test_risk_controller_never_approves_live_orders() -> None:
    result = RiskController().approve(signal(), quote(), portfolio(), router_eligible=True, mode="live", now=NOW)
    assert not result.approved and result.reason == "live_mode_disabled_in_phase_4"


def test_risk_controller_enforces_strategy_stop_preferences() -> None:
    controller = RiskController()
    assert controller.approve(signal("A", stop=None), quote(), portfolio(), router_eligible=True, now=NOW).reason == "technical_stop_required_for_strategy"
    assert controller.approve(signal("C", stop="95", target=None), quote(), portfolio(), router_eligible=True, now=NOW).reason == "ftf_rftf_must_not_use_technical_stop"


def test_profit_floors_and_minimum_managed_equity_are_enforced() -> None:
    controller = RiskController()
    low_reward = controller.approve(signal("A", target="106"), quote(), portfolio(), router_eligible=True, now=NOW)
    assert not low_reward.approved and low_reward.reason == "expected_net_reward_below_minimum"
    small_account = controller.approve(signal(), quote(), portfolio(equity=Decimal("69")), router_eligible=True, now=NOW)
    assert small_account.reason == "account_equity_below_minimum"
    low_ftf_target = signal("C", stop=None, target=None)
    low_ftf_target = StrategySignal(low_ftf_target.strategy, low_ftf_target.symbol, low_ftf_target.direction,
                                    low_ftf_target.timeframe, low_ftf_target.setup_quality, low_ftf_target.reference_price,
                                    low_ftf_target.entry_timing, None, None, details={"net_profit_target": .5})
    assert controller.approve(low_ftf_target, quote(), portfolio(), router_eligible=True, now=NOW).reason == "below_minimum_net_profit_target"


def test_paper_engine_uses_bid_ask_fees_slippage_and_partial_fill() -> None:
    engine = PaperTradingEngine(Decimal("1000"), fee_rate_per_side=Decimal(".001"), slippage_rate_per_side=Decimal(".001"))
    decision = RiskDecision(True, "ok", Decimal("1"), Decimal("100"), Decimal("1"), Decimal(".4"), False, Decimal("10"))
    position, entry = engine.open(signal(), decision, quote(), fill_fraction=Decimal(".5"), now=NOW)
    assert entry.status == "partially_filled" and position.quantity == Decimal(".5")
    assert position.entry_price > Decimal("100.01")
    close = engine.close(position.trade_id, quote(bid="102", ask="102.02", at=NOW + timedelta(seconds=10)), exit_reason="target")
    assert close.exit_price < Decimal("102")
    assert close.fees > 0 and close.net_pnl < close.gross_pnl
    assert engine.realized_pnl == close.net_pnl


def test_paper_shorts_are_simulated_and_emergency_boundary_is_checked() -> None:
    engine = PaperTradingEngine(Decimal("1000"))
    decision = RiskDecision(True, "ok", Decimal(".5"), Decimal("50"), Decimal("1"), Decimal(".4"), True, Decimal("1"))
    position, _ = engine.open(signal("C", "short", None, None), decision, quote(), now=NOW)
    assert position.entry_price < Decimal("99.99")
    manager = PositionExitManager(engine)
    action = manager.evaluate(position, quote(bid="102", ask="102.02", at=NOW + timedelta(seconds=1)), now=NOW + timedelta(seconds=1))
    assert action.close_position and action.reason == "emergency_capital_boundary"
    assert "may exceed" in action.warning


def test_paper_engine_enforces_global_capacity_and_requires_quotes_to_value_equity() -> None:
    engine = PaperTradingEngine(Decimal("1000"), max_open_positions=1)
    decision = RiskDecision(True, "ok", Decimal("1"), Decimal("100"), Decimal("1"), Decimal(".4"), False, Decimal("10"))
    engine.open(signal(), decision, quote(), now=NOW)
    with pytest.raises(ValueError, match="position cap"):
        engine.open(signal("C", symbol="ETH/USD"), decision, quote("ETH/USD"), now=NOW)
    with pytest.raises(ValueError, match="without fresh quotes"):
        engine.equity({})


def test_exit_manager_fails_closed_on_stale_quote_and_does_not_claim_exit() -> None:
    engine = PaperTradingEngine(Decimal("1000"))
    decision = RiskDecision(True, "ok", Decimal("1"), Decimal("100"), Decimal("1"), Decimal(".4"), True, Decimal("10"))
    position, _ = engine.open(signal("C", "long", None, None), decision, quote(), now=NOW)
    action = PositionExitManager(engine).evaluate(
        position, quote(at=NOW - timedelta(seconds=10)), now=NOW
    )
    assert not action.close_position and action.reason == "stale_market_data"


class FakeRepository:
    def __init__(self, *, fail_open: bool = False) -> None:
        self.fail_open = fail_open
        self.opens = []
        self.closes = []

    async def save_open(self, position, order, *, equity_at_entry, estimated_slippage):
        if self.fail_open:
            raise RuntimeError("storage unavailable")
        self.opens.append((position, order, equity_at_entry, estimated_slippage))
        return 1

    async def save_close(self, trade, order):
        self.closes.append((trade, order))


@pytest.mark.asyncio
async def test_paper_service_risk_gates_and_persists_lifecycle() -> None:
    engine = PaperTradingEngine(Decimal("1000"))
    store = FakeRepository()
    service = PaperTradingService(engine, RiskController(), store)
    state = portfolio()
    decision, position, order = await service.open(
        signal(), quote(), state, router_eligible=True, quotes={"BTC/USD": quote()}, now=NOW
    )
    assert decision.approved and position is not None and order is not None
    assert len(store.opens) == 1
    closed = await service.close(position.trade_id, quote(bid="102", ask="102.02"), exit_reason="test", now=NOW + timedelta(seconds=2))
    assert len(store.closes) == 1 and closed.net_pnl == store.closes[0][0].net_pnl
    assert not engine.positions


@pytest.mark.asyncio
async def test_paper_service_rolls_back_if_open_trade_cannot_be_persisted() -> None:
    engine = PaperTradingEngine(Decimal("1000"))
    service = PaperTradingService(engine, RiskController(), FakeRepository(fail_open=True))
    with pytest.raises(RuntimeError, match="storage unavailable"):
        await service.open(signal(), quote(), portfolio(), router_eligible=True,
                           quotes={"BTC/USD": quote()}, now=NOW)
    assert not engine.positions and not engine.orders


def test_exit_manager_arms_cost_adjusted_breakeven_and_respects_max_holding() -> None:
    engine = PaperTradingEngine(Decimal("1000"), fee_rate_per_side=Decimal(".001"), slippage_rate_per_side=Decimal(".001"))
    decision = RiskDecision(True, "ok", Decimal("1"), Decimal("100"), Decimal("1"), Decimal(".4"), False, Decimal("10"))
    position, _ = engine.open(signal(target="120"), decision, quote(), now=NOW)
    manager = PositionExitManager(engine)
    action = manager.evaluate(position, quote(bid="102", ask="102.02", at=NOW + timedelta(seconds=1)), now=NOW + timedelta(seconds=1))
    assert action.reason == "break_even_armed" and position.break_even_armed
    assert action.stop_updated > position.entry_price

    fast = PositionExitManager(engine)
    follow, _ = engine.open(signal("C", "long", None, None, symbol="ETH/USD"), decision, quote("ETH/USD"), now=NOW)
    exit_action = fast.evaluate(follow, quote("ETH/USD", bid="100", ask="100.02", at=NOW + timedelta(seconds=301)), now=NOW + timedelta(seconds=301))
    assert exit_action.close_position and exit_action.reason == "maximum_holding_time"
