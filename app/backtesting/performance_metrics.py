"""Performance metrics based on closed, net-of-cost paper-simulation trades."""

from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable

from app.execution.paper_engine import ClosedPaperTrade


@dataclass(frozen=True, slots=True)
class Metrics:
    trade_count: int
    win_rate: float
    net_profit: float
    profit_factor: float | None
    average_win: float
    average_loss: float
    expectancy: float
    max_drawdown: float
    max_drawdown_fraction: float
    consecutive_wins: int
    consecutive_losses: int


def calculate_metrics(trades: Iterable[ClosedPaperTrade], equity_curve: list[float], initial_equity: float) -> Metrics:
    records = list(trades)
    pnl = [float(trade.net_pnl) for trade in records]
    wins = [value for value in pnl if value > 0]
    losses = [value for value in pnl if value < 0]
    gross_profit, gross_loss = sum(wins), abs(sum(losses))
    peak = float(initial_equity)
    maximum_drawdown = 0.0
    for equity in equity_curve:
        peak = max(peak, equity)
        maximum_drawdown = max(maximum_drawdown, peak - equity)
    max_win_streak = max_loss_streak = current_win = current_loss = 0
    for value in pnl:
        current_win = current_win + 1 if value > 0 else 0
        current_loss = current_loss + 1 if value < 0 else 0
        max_win_streak, max_loss_streak = max(max_win_streak, current_win), max(max_loss_streak, current_loss)
    return Metrics(
        trade_count=len(pnl), win_rate=len(wins) / len(pnl) if pnl else 0.0,
        net_profit=sum(pnl), profit_factor=gross_profit / gross_loss if gross_loss else (None if not gross_profit else float("inf")),
        average_win=sum(wins) / len(wins) if wins else 0.0,
        average_loss=sum(losses) / len(losses) if losses else 0.0,
        expectancy=sum(pnl) / len(pnl) if pnl else 0.0,
        max_drawdown=maximum_drawdown,
        max_drawdown_fraction=maximum_drawdown / peak if peak else 0.0,
        consecutive_wins=max_win_streak, consecutive_losses=max_loss_streak,
    )


def metrics_by_strategy(trades: Iterable[ClosedPaperTrade]) -> dict[str, dict[str, float | int | None]]:
    grouped: dict[str, list[ClosedPaperTrade]] = defaultdict(list)
    for trade in trades:
        grouped[trade.strategy].append(trade)
    return {strategy: {
        "trade_count": len(records),
        "win_rate": sum(t.net_pnl > 0 for t in records) / len(records),
        "net_profit": sum(float(t.net_pnl) for t in records),
    } for strategy, records in grouped.items()}
