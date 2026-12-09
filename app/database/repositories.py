"""Persistence for paper trade lifecycle records in Supabase PostgreSQL."""

from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.models import Order, Position, Trade
from app.execution.paper_engine import ClosedPaperTrade, PaperOrder, PaperPosition


class PaperTradeRepository:
    """Persist paper-only trades, active positions and simulated orders."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions

    async def save_open(self, position: PaperPosition, order: PaperOrder, *, equity_at_entry: Decimal,
                        estimated_slippage: Decimal) -> int:
        async with self.sessions() as session, session.begin():
            trade = Trade(
                mode="paper", strategy=position.signal.strategy, symbol=position.signal.symbol,
                direction=position.signal.direction, timeframe=position.signal.timeframe,
                entry_price=position.entry_price, quantity=position.quantity,
                account_equity_at_entry=equity_at_entry, planned_risk=position.planned_risk,
                minimum_net_profit=position.target_net_profit,
                setup_quality=position.signal.setup_quality, estimated_fees=position.entry_fee * 2,
                estimated_slippage=estimated_slippage, state="open", opened_at=position.entry_time,
            )
            session.add(trade)
            await session.flush()
            session.add(Position(
                trade_id=trade.id, mode="paper", strategy=position.signal.strategy,
                symbol=position.signal.symbol, direction=position.signal.direction,
                quantity=position.quantity, entry_price=position.entry_price,
                current_price=position.entry_price, target_price=position.signal.target_price,
                planned_risk=position.planned_risk, emergency_boundary=position.emergency_loss_limit,
                minimum_net_profit=position.target_net_profit,
                opened_at=position.entry_time,
            ))
            session.add(Order(
                client_order_id=order.client_order_id, exchange_order_id=None, mode="paper",
                symbol=position.signal.symbol, side=order.side, order_type="market", status=order.status,
                quantity=order.requested_quantity, filled_quantity=order.filled_quantity,
                average_fill_price=order.fill_price, fee=position.entry_fee, trade_id=trade.id,
            ))
            await session.flush()
            return int(trade.id)

    async def save_close(self, trade: ClosedPaperTrade, order: PaperOrder) -> None:
        async with self.sessions() as session, session.begin():
            entry = await session.scalar(select(Order).where(Order.client_order_id == trade.trade_id))
            if entry is None or entry.trade_id is None:
                raise LookupError("Paper trade entry record was not found")
            record = await session.get(Trade, entry.trade_id)
            if record is None or record.state != "open":
                raise LookupError("Paper trade is not open in the database")
            record.exit_price = trade.exit_price
            record.closed_at = trade.exit_time
            record.gross_pnl = trade.gross_pnl
            record.actual_fees = trade.fees
            record.net_pnl = trade.net_pnl
            record.exit_reason = trade.exit_reason
            record.state = "closed"
            await session.execute(delete(Position).where(Position.trade_id == record.id))
            session.add(Order(
                client_order_id=order.client_order_id, exchange_order_id=None, mode="paper",
                symbol=trade.symbol, side=order.side, order_type="market", status=order.status,
                quantity=order.requested_quantity, filled_quantity=order.filled_quantity,
                average_fill_price=order.fill_price, fee=trade.fees - record.estimated_fees / 2,
                trade_id=record.id,
            ))
