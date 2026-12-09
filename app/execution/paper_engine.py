"""Paper-only execution with bid/ask fills, slippage, fees and partial fills."""

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from app.risk.risk_controller import MarketQuote, RiskDecision
from app.strategies.base_strategy import StrategySignal


@dataclass(slots=True)
class PaperPosition:
    trade_id: str
    signal: StrategySignal
    quantity: Decimal
    entry_price: Decimal
    entry_fee: Decimal
    entry_time: datetime
    planned_risk: Decimal
    emergency_loss_limit: Decimal
    reserved_notional: Decimal
    best_favourable_price: Decimal
    worst_adverse_price: Decimal
    active_stop_price: Decimal | None = None
    target_net_profit: Decimal | None = None
    break_even_armed: bool = False
    state: str = "open"


@dataclass(frozen=True, slots=True)
class PaperOrder:
    client_order_id: str
    trade_id: str
    side: str
    status: str
    requested_quantity: Decimal
    filled_quantity: Decimal
    fill_price: Decimal | None


@dataclass(frozen=True, slots=True)
class ClosedPaperTrade:
    trade_id: str
    symbol: str
    strategy: str
    direction: str
    quantity: Decimal
    entry_price: Decimal
    exit_price: Decimal
    entry_time: datetime
    exit_time: datetime
    gross_pnl: Decimal
    fees: Decimal
    net_pnl: Decimal
    exit_reason: str


class PaperTradingEngine:
    """In-memory paper account. It has no exchange order API or live-mode path."""

    def __init__(self, starting_balance: Decimal = Decimal("100"), *,
                 fee_rate_per_side: Decimal = Decimal("0.0026"),
                 slippage_rate_per_side: Decimal = Decimal("0.0005"),
                 max_open_positions: int = 2) -> None:
        if starting_balance < Decimal("70") or min(fee_rate_per_side, slippage_rate_per_side) < 0:
            raise ValueError("Paper starting balance must be at least $70 and cost assumptions must be valid")
        if not 1 <= max_open_positions <= 2:
            raise ValueError("Paper engine position cap must be between one and two")
        self.starting_balance = starting_balance
        self.fee_rate = fee_rate_per_side
        self.slippage_rate = slippage_rate_per_side
        self.max_open_positions = max_open_positions
        self.realized_pnl = Decimal("0")
        self.positions: dict[str, PaperPosition] = {}
        self.orders: list[PaperOrder] = []
        self.closed_trades: list[ClosedPaperTrade] = []

    @property
    def reserved_notional(self) -> Decimal:
        return sum((position.reserved_notional + position.entry_fee for position in self.positions.values()), Decimal("0"))

    @property
    def available_balance(self) -> Decimal:
        return max(Decimal("0"), self.starting_balance + self.realized_pnl - self.reserved_notional)

    def equity(self, quotes: dict[str, MarketQuote]) -> Decimal:
        missing = {position.signal.symbol for position in self.positions.values()} - set(quotes)
        if missing:
            raise ValueError(f"Cannot value open positions without fresh quotes: {sorted(missing)}")
        return self.starting_balance + self.realized_pnl + sum(
            (self.unrealized_net(position, quotes[position.signal.symbol]) for position in self.positions.values()
             if position.signal.symbol in quotes), Decimal("0"))

    def unrealized_net(self, position: PaperPosition, quote: MarketQuote) -> Decimal:
        exit_price = self._exit_fill(position.signal.direction, quote)
        gross = self._gross_pnl(position.signal.direction, position.entry_price, exit_price, position.quantity)
        exit_fee = exit_price * position.quantity * self.fee_rate
        return gross - position.entry_fee - exit_fee

    def open(self, signal: StrategySignal, decision: RiskDecision, quote: MarketQuote, *,
             fill_fraction: Decimal = Decimal("1"), now: datetime | None = None) -> tuple[PaperPosition, PaperOrder]:
        """Open a simulated position only from an approved paper risk decision."""
        if not decision.approved or decision.quantity is None or decision.emergency_loss_limit is None:
            raise ValueError("Paper execution requires an approved risk decision")
        if (quote.symbol != signal.symbol or quote.bid <= 0 or quote.ask < quote.bid or
            quote.captured_at.tzinfo is None):
            raise ValueError("Paper execution requires a valid current quote for the candidate pair")
        if not Decimal("0") < fill_fraction <= Decimal("1"):
            raise ValueError("fill_fraction must be in (0, 1]")
        if any(p.signal.symbol == signal.symbol for p in self.positions.values()):
            raise ValueError("A paper position already exists for this pair")
        if len(self.positions) >= self.max_open_positions:
            raise ValueError("Paper engine global position cap has been reached")
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is None:
            raise ValueError("Execution timestamp must be timezone-aware")
        quantity = decision.quantity * fill_fraction
        entry_price = self._entry_fill(signal.direction, quote)
        entry_fee = entry_price * quantity * self.fee_rate
        notional = entry_price * quantity
        if notional + entry_fee > self.available_balance:
            raise ValueError("Paper balance cannot fund the simulated fill")
        trade_id = str(uuid4())
        position = PaperPosition(
            trade_id, signal, quantity, entry_price, entry_fee, now.astimezone(timezone.utc),
            decision.planned_risk or Decimal("0"), decision.emergency_loss_limit, notional,
            entry_price, entry_price, signal.stop_price,
            Decimal(str(signal.details.get("net_profit_target", signal.details.get("minimum_net_profit"))))
            if ("net_profit_target" in signal.details or "minimum_net_profit" in signal.details) else None,
        )
        self.positions[trade_id] = position
        status = "filled" if fill_fraction == 1 else "partially_filled"
        order = PaperOrder(trade_id, trade_id, "buy" if signal.direction == "long" else "sell",
                           status, decision.quantity, quantity, entry_price)
        self.orders.append(order)
        return position, order

    def close(self, trade_id: str, quote: MarketQuote, *, exit_reason: str,
              now: datetime | None = None) -> ClosedPaperTrade:
        """Close a paper long at bid or paper short at ask, with adverse slippage."""
        if trade_id not in self.positions:
            raise KeyError("Unknown or already closed paper position")
        position = self.positions[trade_id]
        if quote.symbol != position.signal.symbol or quote.bid <= 0 or quote.ask < quote.bid:
            raise ValueError("Paper close requires a valid quote for the position pair")
        self.positions.pop(trade_id)
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is None:
            raise ValueError("Execution timestamp must be timezone-aware")
        exit_price = self._exit_fill(position.signal.direction, quote)
        gross = self._gross_pnl(position.signal.direction, position.entry_price, exit_price, position.quantity)
        exit_fee = exit_price * position.quantity * self.fee_rate
        fees = position.entry_fee + exit_fee
        net = gross - fees
        position.state = "closed"
        self.realized_pnl += net
        closed = ClosedPaperTrade(position.trade_id, position.signal.symbol, position.signal.strategy,
                                  position.signal.direction, position.quantity, position.entry_price, exit_price,
                                  position.entry_time, now.astimezone(timezone.utc), gross, fees, net, exit_reason)
        self.closed_trades.append(closed)
        self.orders.append(PaperOrder(str(uuid4()), trade_id,
                                      "sell" if position.signal.direction == "long" else "buy",
                                      "filled", position.quantity, position.quantity, exit_price))
        return closed

    def abort_unpersisted_open(self, trade_id: str) -> None:
        """Roll back an in-memory paper open if required database persistence fails."""
        if trade_id in self.positions:
            self.positions.pop(trade_id)
            self.orders = [order for order in self.orders if order.trade_id != trade_id]

    def _entry_fill(self, direction: str, quote: MarketQuote) -> Decimal:
        base = quote.ask if direction == "long" else quote.bid
        return base * (1 + self.slippage_rate if direction == "long" else 1 - self.slippage_rate)

    def _exit_fill(self, direction: str, quote: MarketQuote) -> Decimal:
        base = quote.bid if direction == "long" else quote.ask
        return base * (1 - self.slippage_rate if direction == "long" else 1 + self.slippage_rate)

    @staticmethod
    def _gross_pnl(direction: str, entry: Decimal, exit_: Decimal, quantity: Decimal) -> Decimal:
        return (exit_ - entry) * quantity if direction == "long" else (entry - exit_) * quantity
