from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pandas as pd
import pytest

from app.backtesting.backtest_engine import BacktestConfig, BacktestEngine
from app.backtesting.walk_forward import walk_forward_splits
from app.strategies.base_strategy import StrategySignal


START = datetime(2026, 1, 1, tzinfo=timezone.utc)


def ohlcv(rows: list[tuple[float, float, float, float]]) -> pd.DataFrame:
    index = pd.DatetimeIndex([START + timedelta(minutes=i) for i in range(len(rows))])
    return pd.DataFrame([{"open": o, "high": h, "low": l, "close": c, "volume": 1000, "is_final": True}
                         for o, h, l, c in rows], index=index)


def candidate(*, entry_timing: str = "confirmation_close", stop: str = "95", target: str = "120") -> StrategySignal:
    return StrategySignal("A", "BTC/USD", "long", "1m", 90, Decimal("100"), entry_timing,
                          Decimal(stop), Decimal(target), details={"minimum_net_profit": 2})


def test_backtest_uses_closed_history_and_stop_first_when_stop_and_target_share_bar() -> None:
    frame = ohlcv([(100, 101, 99, 100), (100, 101, 99, 100), (100, 121, 94, 110)])
    calls = []

    def provider(symbol, timeframe, histories):
        history_length = len(histories[(symbol, timeframe)])
        calls.append(history_length)
        return candidate() if history_length == 2 else None

    result = BacktestEngine().run({("BTC/USD", "1m"): frame}, provider,
                                  router_gate=lambda signal, history: True)
    assert calls == [1, 2, 3]
    assert result.metrics.trade_count == 1
    assert result.trades[0].exit_reason == "protective_stop"
    assert result.trades[0].net_pnl < 0


def test_mean_reversion_entry_waits_for_the_next_bar_open() -> None:
    frame = ohlcv([(100, 101, 99, 100), (100, 101, 99, 100),
                   (101, 102, 100.5, 101.5), (102, 103, 101, 102.5)])

    def provider(symbol, timeframe, histories):
        return candidate(entry_timing="next_bar_open") if len(histories[(symbol, timeframe)]) == 2 else None

    result = BacktestEngine(BacktestConfig(starting_equity=Decimal("100"))).run(
        {("BTC/USD", "1m"): frame}, provider, router_gate=lambda signal, history: True
    )
    assert result.metrics.trade_count == 1
    assert result.trades[0].entry_time == START + timedelta(minutes=2)
    assert result.trades[0].entry_price > Decimal("101")
    assert result.trades[0].exit_reason == "end_of_data"


def test_backtest_validation_and_walk_forward_windows_are_chronological() -> None:
    frame = ohlcv([(100, 101, 99, 100)] * 10)
    splits = list(walk_forward_splits(frame, train_bars=4, test_bars=2, step_bars=2))
    assert len(splits) == 3
    for train, test in splits:
        assert train.index[-1] < test.index[0]
    with pytest.raises(ValueError, match="timezone-aware"):
        BacktestEngine().run({("BTC/USD", "1m"): frame.reset_index(drop=True)}, lambda *args: None)
    with pytest.raises(ValueError, match=r"at least \$70"):
        BacktestEngine(BacktestConfig(starting_equity=Decimal("69")))
