"""Risk-gated paper orchestration with durable Supabase records."""

import asyncio
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal

from app.database.repositories import PaperTradeRepository
from app.execution.paper_engine import ClosedPaperTrade, PaperOrder, PaperPosition, PaperTradingEngine
from app.risk.risk_controller import MarketQuote, OpenRisk, PortfolioState, RiskController, RiskDecision
from app.strategies.base_strategy import StrategySignal


class PaperTradingService:
    """Only path that combines signal routing, global risk and paper persistence."""

    def __init__(self, engine: PaperTradingEngine, risk: RiskController, repository: PaperTradeRepository) -> None:
        self.engine, self.risk, self.repository = engine, risk, repository
        self._lock = asyncio.Lock()

    async def open(self, signal: StrategySignal, quote: MarketQuote, state: PortfolioState, *,
                   router_eligible: bool, quotes: dict[str, MarketQuote],
                   now: datetime | None = None) -> tuple[RiskDecision, PaperPosition | None, PaperOrder | None]:
        async with self._lock:
            base_equity = self.engine.equity(quotes) if self.engine.positions else self.engine.starting_balance + self.engine.realized_pnl
            open_positions = tuple(
                OpenRisk(item.signal.symbol, item.signal.direction, item.planned_risk, item.reserved_notional)
                for item in self.engine.positions.values()
            )
            synced = replace(state, equity=base_equity, available_balance=self.engine.available_balance,
                             open_positions=open_positions,
                             pending_symbols=frozenset(p.signal.symbol for p in self.engine.positions.values()))
            decision = self.risk.approve(signal, quote, synced, router_eligible=router_eligible, mode="paper", now=now)
            if not decision.approved:
                return decision, None, None
            position, order = self.engine.open(signal, decision, quote, now=now)
            try:
                await self.repository.save_open(position, order, equity_at_entry=base_equity,
                                                estimated_slippage=position.entry_price * position.quantity * self.engine.slippage_rate * 2)
            except Exception:
                self.engine.abort_unpersisted_open(position.trade_id)
                raise
            return decision, position, order

    async def close(self, trade_id: str, quote: MarketQuote, *, exit_reason: str,
                    now: datetime | None = None) -> ClosedPaperTrade:
        async with self._lock:
            position = self.engine.positions.get(trade_id)
            if position is None:
                raise KeyError("Unknown paper position")
            if quote.symbol != position.signal.symbol or quote.bid <= 0 or quote.ask < quote.bid or quote.captured_at.tzinfo is None:
                raise ValueError("Paper close requires a valid quote for the position pair")
            now = now or datetime.now(position.entry_time.tzinfo)
            if now.tzinfo is None:
                raise ValueError("Paper close timestamp must be timezone-aware")
            age = (now.astimezone(timezone.utc) - quote.captured_at.astimezone(timezone.utc)).total_seconds()
            if age < -1 or age > self.risk.config.max_quote_age_seconds:
                raise ValueError("Paper close requires a fresh market quote")
            preview = self._preview_close(position, quote, exit_reason, now)
            exit_order = PaperOrder("close-" + trade_id, trade_id,
                                    "sell" if position.signal.direction == "long" else "buy",
                                    "filled", position.quantity, position.quantity, preview.exit_price)
            await self.repository.save_close(preview, exit_order)
            actual = self.engine.close(trade_id, quote, exit_reason=exit_reason, now=now)
            return actual

    def _preview_close(self, position: PaperPosition, quote: MarketQuote, reason: str,
                       now: datetime | None) -> ClosedPaperTrade:
        exit_price = self.engine._exit_fill(position.signal.direction, quote)
        gross = self.engine._gross_pnl(position.signal.direction, position.entry_price, exit_price, position.quantity)
        exit_fee = exit_price * position.quantity * self.engine.fee_rate
        fees = position.entry_fee + exit_fee
        exit_time = now or datetime.now(position.entry_time.tzinfo)
        return ClosedPaperTrade(position.trade_id, position.signal.symbol, position.signal.strategy,
                                position.signal.direction, position.quantity, position.entry_price, exit_price,
                                position.entry_time, exit_time, gross, fees, gross - fees, reason)
