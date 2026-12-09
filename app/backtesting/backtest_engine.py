"""Event-driven OHLC backtest runner with no future candles exposed to signals."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Callable, Mapping

import pandas as pd

from app.backtesting.performance_metrics import Metrics, calculate_metrics, metrics_by_strategy
from app.execution.exit_manager import ExitConfig, PositionExitManager
from app.execution.paper_engine import ClosedPaperTrade, PaperTradingEngine
from app.risk.risk_controller import MarketQuote, OpenRisk, PortfolioState, RiskConfig, RiskController
from app.strategies.base_strategy import StrategySignal

HistoryMap = Mapping[tuple[str, str], pd.DataFrame]
SignalProvider = Callable[[str, str, HistoryMap], StrategySignal | None]
RouterGate = Callable[[StrategySignal, HistoryMap], bool]


@dataclass(frozen=True, slots=True)
class BacktestConfig:
    starting_equity: Decimal = Decimal("100")
    fee_rate_per_side: Decimal = Decimal("0.0026")
    slippage_rate_per_side: Decimal = Decimal("0.0005")
    spread_fraction: Decimal = Decimal("0.0002")
    risk_per_trade: Decimal = Decimal("0.01")
    aggregate_risk_fraction: Decimal = Decimal("0.02")
    max_positions: int = 2
    max_daily_loss_fraction: Decimal = Decimal("0.03")
    max_daily_drawdown_fraction: Decimal = Decimal("0.03")
    min_setup_quality: int = 80
    max_holding_seconds: int = 300


@dataclass(frozen=True, slots=True)
class EquityPoint:
    timestamp: datetime
    equity: Decimal


@dataclass(frozen=True, slots=True)
class BacktestResult:
    trades: tuple[ClosedPaperTrade, ...]
    equity_curve: tuple[EquityPoint, ...]
    metrics: Metrics
    by_strategy: dict[str, dict[str, float | int | None]]
    rejected_signals: int


class BacktestEngine:
    """Run one portfolio over synchronized symbol/timeframe OHLCV histories.

    The signal provider sees only history through the just-closed bar. Mean
    reversion candidates marked `next_bar_open` queue until the next matching
    bar; confirmation-close candidates fill after their signal bar closes.
    """

    def __init__(self, config: BacktestConfig | None = None) -> None:
        self.config = config or BacktestConfig()
        c = self.config
        if c.starting_equity < Decimal("70"):
            raise ValueError("Backtest starting equity must be at least $70")
        if c.spread_fraction < 0 or c.max_positions not in {1, 2}:
            raise ValueError("Backtest configuration is invalid")
        self.risk = RiskController(RiskConfig(
            max_positions=c.max_positions, risk_per_trade=c.risk_per_trade,
            aggregate_risk_fraction=c.aggregate_risk_fraction,
            max_daily_loss_fraction=c.max_daily_loss_fraction,
            max_daily_drawdown_fraction=c.max_daily_drawdown_fraction,
            min_setup_quality=c.min_setup_quality,
        ))

    def run(self, data: Mapping[tuple[str, str], pd.DataFrame], signal_provider: SignalProvider,
            *, router_gate: RouterGate | None = None) -> BacktestResult:
        normalized = {key: self._normalize_frame(frame, key[1]) for key, frame in data.items()}
        events: dict[datetime, list[tuple[str, str, pd.Series]]] = defaultdict(list)
        for (symbol, timeframe), frame in normalized.items():
            for timestamp, row in frame.iterrows():
                events[timestamp.to_pydatetime()].append((symbol, timeframe, row))
        if not events:
            raise ValueError("Backtest requires at least one candle")

        engine = PaperTradingEngine(self.config.starting_equity,
                                    fee_rate_per_side=self.config.fee_rate_per_side,
                                    slippage_rate_per_side=self.config.slippage_rate_per_side,
                                    max_open_positions=self.config.max_positions)
        exit_manager = PositionExitManager(engine, ExitConfig(max_holding_seconds=self.config.max_holding_seconds))
        histories: dict[tuple[str, str], list[dict]] = {key: [] for key in normalized}
        latest_quotes: dict[str, MarketQuote] = {}
        pending: dict[tuple[str, str], StrategySignal] = {}
        equity_points: list[EquityPoint] = []
        daily_start = self.config.starting_equity
        daily_peak = daily_start
        current_day = None
        rejected = 0

        for timestamp in sorted(events):
            batch = sorted(events[timestamp], key=lambda item: (item[0], item[1]))
            day = timestamp.date()
            if day != current_day:
                current_day = day
                daily_start = engine.starting_balance + engine.realized_pnl
                daily_peak = daily_start

            # At the timestamp open, execute queued next-open orders using the new bar's open.
            for symbol, timeframe, row in batch:
                key = (symbol, timeframe)
                open_quote = self._quote(symbol, float(row.open), timestamp, engine)
                latest_quotes[symbol] = open_quote
                signal = pending.pop(key, None)
                if signal is not None:
                    if not self._try_open(engine, signal, open_quote, latest_quotes, daily_start, daily_peak, timestamp, True):
                        rejected += 1

            # Process exits from intrabar extremes. If both stop and target are touched,
            # the adverse stop takes priority because OHLC cannot reveal path ordering.
            for symbol, timeframe, row in batch:
                for position in list(engine.positions.values()):
                    if position.signal.symbol == symbol and position.signal.timeframe == timeframe:
                        reason, ref_price = self._bar_exit(position, row, timestamp, engine, exit_manager)
                        if reason:
                            engine.close(position.trade_id, self._quote(symbol, ref_price, timestamp, engine),
                                         exit_reason=reason, now=timestamp)

            # Record closed bars before asking strategies for a decision.
            for symbol, timeframe, row in batch:
                key = (symbol, timeframe)
                close_quote = self._quote(symbol, float(row.close), timestamp, engine)
                latest_quotes[symbol] = close_quote
                record = row.to_dict()
                record["is_final"] = True
                histories[key].append(record)
            history_frames: dict[tuple[str, str], pd.DataFrame] = {
                key: pd.DataFrame(rows) for key, rows in histories.items() if rows
            }

            seen_symbols: set[str] = set()
            for symbol, timeframe, row in batch:
                key = (symbol, timeframe)
                if symbol in seen_symbols or key not in history_frames or key in pending:
                    continue
                candidate = signal_provider(symbol, timeframe, history_frames)
                if candidate is None:
                    continue
                seen_symbols.add(symbol)
                if candidate.symbol != symbol or candidate.timeframe != timeframe or not (router_gate and router_gate(candidate, history_frames)):
                    rejected += 1
                    continue
                if candidate.entry_timing == "next_bar_open":
                    pending[key] = candidate
                elif candidate.entry_timing == "confirmation_close":
                    if not self._try_open(engine, candidate, latest_quotes[symbol], latest_quotes, daily_start, daily_peak, timestamp, True):
                        rejected += 1
                else:
                    rejected += 1

            # Refresh all known position markets using closes available as of this event.
            open_symbols = {p.signal.symbol for p in engine.positions.values()}
            marks = {symbol: latest_quotes[symbol] for symbol in open_symbols if symbol in latest_quotes}
            if not engine.positions:
                equity = engine.starting_balance + engine.realized_pnl
                equity_points.append(EquityPoint(timestamp, equity))
            elif len(marks) == len(open_symbols):
                equity = engine.equity(marks)
                daily_peak = max(daily_peak, equity)
                equity_points.append(EquityPoint(timestamp, equity))

        # Mark-to-market any positions still open at the end of data; the result includes
        # a deterministic end-of-data close for complete net metrics.
        rejected += len(pending)
        if engine.positions:
            last_time = max(events)
            for position in list(engine.positions.values()):
                quote = latest_quotes.get(position.signal.symbol)
                if quote:
                    engine.close(position.trade_id, quote, exit_reason="end_of_data", now=last_time)
            equity_points.append(EquityPoint(last_time, self.config.starting_equity + engine.realized_pnl))
        trades = tuple(engine.closed_trades)
        values = [float(point.equity) for point in equity_points]
        metrics = calculate_metrics(trades, values, float(self.config.starting_equity))
        return BacktestResult(trades, tuple(equity_points), metrics, metrics_by_strategy(trades), rejected)

    def _try_open(self, engine: PaperTradingEngine, signal: StrategySignal, quote: MarketQuote,
                  quotes: dict[str, MarketQuote], daily_start: Decimal, daily_peak: Decimal,
                  timestamp: datetime, router_eligible: bool) -> bool:
        if engine.positions:
            equity = engine.equity({p.signal.symbol: quotes[p.signal.symbol] for p in engine.positions.values()})
        else:
            equity = engine.starting_balance + engine.realized_pnl
        open_risk = tuple(OpenRisk(p.signal.symbol, p.signal.direction, p.planned_risk, p.reserved_notional)
                          for p in engine.positions.values())
        state = PortfolioState(
            equity=equity, available_balance=engine.available_balance, open_positions=open_risk,
            pending_symbols=frozenset(p.signal.symbol for p in engine.positions.values()),
            daily_pnl=engine.realized_pnl - (daily_start - engine.starting_balance),
            daily_drawdown=max(Decimal("0"), daily_peak - equity),
        )
        decision = self.risk.approve(signal, quote, state, router_eligible=router_eligible, mode="paper", now=timestamp)
        if not decision.approved:
            return False
        engine.open(signal, decision, quote, now=timestamp)
        return True

    def _bar_exit(self, position, row: pd.Series, timestamp: datetime, engine: PaperTradingEngine,
                  exit_manager: PositionExitManager) -> tuple[str | None, float]:
        direction = position.signal.direction
        opn, high, low, close = map(float, (row.open, row.high, row.low, row.close))
        stop = position.active_stop_price
        if stop is not None:
            hit = low <= float(stop) if direction == "long" else high >= float(stop)
            if hit:
                ref = min(opn, float(stop)) if direction == "long" else max(opn, float(stop))
                return "protective_stop", ref

        adverse = low if direction == "long" else high
        adverse_quote = self._quote(position.signal.symbol, adverse, timestamp, engine)
        if engine.unrealized_net(position, adverse_quote) <= -position.emergency_loss_limit:
            return "emergency_capital_boundary", adverse

        target = position.signal.target_price
        if target is not None:
            hit = high >= float(target) if direction == "long" else low <= float(target)
            if hit:
                reference = max(opn, float(target)) if direction == "long" else min(opn, float(target))
                target_quote = self._quote(position.signal.symbol, reference, timestamp, engine)
                if position.target_net_profit is None or engine.unrealized_net(position, target_quote) >= position.target_net_profit:
                    return "strategy_target", reference

        if position.target_net_profit is not None:
            favourable = high if direction == "long" else low
            favourable_quote = self._quote(position.signal.symbol, favourable, timestamp, engine)
            if engine.unrealized_net(position, favourable_quote) >= position.target_net_profit:
                return "net_profit_target", self._net_target_reference(position, favourable, timestamp, engine)

        elapsed = (timestamp - position.entry_time).total_seconds()
        if position.signal.strategy in {"C", "D"} and elapsed >= self.config.max_holding_seconds:
            return "maximum_holding_time", close
        close_quote = self._quote(position.signal.symbol, close, timestamp, engine)
        action = exit_manager.evaluate(position, close_quote, now=timestamp)
        if action.close_position:
            return action.reason, close
        return None, close

    def _net_target_reference(self, position, favourable: float, timestamp: datetime,
                              engine: PaperTradingEngine) -> float:
        """Find the first reference price at which the simulated net target is met."""
        entry = float(position.entry_price)
        if position.signal.direction == "long":
            low_bound, high_bound = entry * .5, favourable
        else:
            low_bound, high_bound = favourable, entry * 1.5
        for _ in range(60):
            mid = (low_bound + high_bound) / 2
            quote = self._quote(position.signal.symbol, mid, timestamp, engine)
            net = engine.unrealized_net(position, quote)
            if position.signal.direction == "long":
                if net >= position.target_net_profit:
                    high_bound = mid
                else:
                    low_bound = mid
            else:
                if net >= position.target_net_profit:
                    low_bound = mid
                else:
                    high_bound = mid
        return high_bound if position.signal.direction == "long" else low_bound

    def _quote(self, symbol: str, reference: float, timestamp: datetime, engine: PaperTradingEngine) -> MarketQuote:
        price = Decimal(str(reference))
        half_spread = self.config.spread_fraction / 2
        return MarketQuote(symbol, price * (1 - half_spread), price * (1 + half_spread), timestamp,
                           max(engine.starting_balance * 100, Decimal("1")))

    @staticmethod
    def _normalize_frame(frame: pd.DataFrame, timeframe: str) -> pd.DataFrame:
        if timeframe not in {"1m", "5m"}:
            raise ValueError("Backtests only support 1m and 5m timeframes")
        required = {"open", "high", "low", "close", "volume"}
        if not required.issubset(frame.columns):
            raise ValueError(f"Missing OHLCV columns: {sorted(required - set(frame.columns))}")
        result = frame.copy()
        if "timestamp" in result.columns:
            result.index = pd.to_datetime(result.pop("timestamp"), utc=True)
        if not isinstance(result.index, pd.DatetimeIndex) or result.index.tz is None:
            raise ValueError("Backtest index or timestamp column must be timezone-aware")
        if not result.index.is_monotonic_increasing or result.index.has_duplicates:
            raise ValueError("Backtest candles must be strictly chronological without duplicates")
        for col in ("open", "high", "low", "close", "volume"):
            result[col] = pd.to_numeric(result[col], errors="raise")
        if (result[["open", "high", "low", "close"]] <= 0).any().any() or (result.volume < 0).any():
            raise ValueError("Backtest OHLCV values are invalid")
        if ((result.high < result[["open", "low", "close"]].max(axis=1)) |
            (result.low > result[["open", "high", "close"]].min(axis=1))).any():
            raise ValueError("Backtest candles have invalid OHLC bounds")
        return result
