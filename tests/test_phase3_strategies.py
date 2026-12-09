from decimal import Decimal

import numpy as np
import pandas as pd
import pytest

from app.intelligence.confidence_engine import ConfidenceEngine, WEIGHTS
from app.intelligence.signal_router import route_signals
from app.market.regime_detector import Regime, RegimeAssessment
from app.strategies.follow_through import FollowThroughStrategy
from app.strategies.mean_reversion import MeanReversionStrategy
from app.strategies.reverse_follow_through import ReverseFollowThroughStrategy
from app.strategies.smc_amd import SmcAmdStrategy


def flat_frame(count: int = 50) -> pd.DataFrame:
    close = np.full(count, 100.0)
    return pd.DataFrame({"open": close, "high": close + .1, "low": close - .1,
                         "close": close, "volume": np.full(count, 100.0), "is_final": True})


def test_confidence_is_bounded_and_requires_complete_strategy_factors() -> None:
    engine = ConfidenceEngine()
    assert engine.score("A", {key: 1 for key in WEIGHTS["A"]}) == 100
    assert engine.score("C", {key: .8 for key in WEIGHTS["C"]}) == 80
    with pytest.raises(ValueError, match="Factor mismatch"):
        engine.score("A", {"band_extension": 1})
    with pytest.raises(ValueError, match="between 0 and 1"):
        engine.score("B", {key: 1.1 for key in WEIGHTS["B"]})


def test_mean_reversion_emits_long_only_when_all_conditions_and_range_match() -> None:
    candles = flat_frame(25)
    candles["rsi_14"] = 50.0
    candles["bb_middle_20"] = 100.0
    candles["bb_upper_20"] = 101.0
    candles["bb_lower_20"] = 99.0
    candles.loc[24, ["open", "high", "low", "close", "rsi_14"]] = [94.4, 95.3, 94.0, 95.2, 25]
    signal = MeanReversionStrategy().evaluate("BTC/USD", candles, timeframe="1m", regime="ranging")
    assert signal is not None
    assert signal.direction == "long" and signal.entry_timing == "next_bar_open"
    assert signal.reference_price == Decimal("95.2")
    assert signal.stop_price == Decimal("94.0") and signal.target_price == Decimal("100.0")
    assert MeanReversionStrategy().evaluate("BTC/USD", candles, timeframe="1m", regime="trending") is None


def test_mean_reversion_rejects_unfinished_signal_candle() -> None:
    candles = flat_frame(25)
    candles["rsi_14"] = 25.0
    candles["bb_middle_20"] = 100.0
    candles["bb_upper_20"] = 101.0
    candles["bb_lower_20"] = 99.0
    candles.loc[24, ["open", "high", "low", "close"]] = [94.4, 95.3, 94.0, 95.2]
    candles.loc[24, "is_final"] = False
    assert MeanReversionStrategy().evaluate("BTC/USD", candles, regime="ranging") is None


def test_smc_requires_5m_sweep_volume_poi_retest_and_1m_mss() -> None:
    five = flat_frame(50)
    five.loc[35, ["open", "high", "low", "close", "volume"]] = [100.0, 100.1, 99.8, 99.95, 250]
    five.loc[37, ["open", "high", "low", "close"]] = [100.2, 100.6, 100.3, 100.5]
    one = flat_frame(30)
    one.loc[29, ["open", "high", "low", "close"]] = [100.15, 100.4, 100.1, 100.35]
    signal = SmcAmdStrategy().evaluate("BTC/USD", five, candles_1m=one, regime="trending")
    assert signal is not None
    assert signal.direction == "long" and signal.timeframe == "1m"
    assert signal.details["poi_kind"] == "fvg"
    assert signal.details["sweep_volume_ratio"] >= 1.8
    assert signal.stop_price < signal.reference_price < signal.target_price
    assert SmcAmdStrategy().evaluate("BTC/USD", five, candles_1m=one, regime="neutral") is None


def ftf_frame(direction: str = "long") -> pd.DataFrame:
    candles = flat_frame(30)
    if direction == "long":
        candles.loc[25, ["open", "high", "low", "close", "volume"]] = [100, 101.1, 99.9, 101, 200]
        candles.loc[26:28, ["open", "high", "low", "close"]] = [100.8, 100.95, 100.5, 100.7]
        candles.loc[29, ["open", "high", "low", "close"]] = [100.95, 101.4, 100.9, 101.3]
    else:
        candles.loc[25, ["open", "high", "low", "close", "volume"]] = [101, 101.1, 99.9, 100, 200]
        candles.loc[26:28, ["open", "high", "low", "close"]] = [100.2, 100.5, 100.05, 100.3]
        candles.loc[29, ["open", "high", "low", "close"]] = [100.05, 100.1, 99.6, 99.7]
    return candles


@pytest.mark.parametrize("direction", ["long", "short"])
def test_follow_through_both_directions_scale_net_target_and_have_no_technical_stop(direction: str) -> None:
    strat = FollowThroughStrategy()
    signal = strat.evaluate("BTC/USD", ftf_frame(direction), equity=200, expected_round_trip_cost=.08)
    assert signal is not None and signal.direction == direction
    assert signal.stop_price is None
    assert signal.details["net_profit_target"] == pytest.approx(1.30)
    assert signal.details["gross_profit_target"] == pytest.approx(1.38)
    assert signal.details["emergency_boundary_required"] is True
    assert signal.setup_quality >= 80
    assert strat.scaled_net_target(70) >= .65


def test_ftf_rejects_other_timeframes_and_invalid_target_equity() -> None:
    strat = FollowThroughStrategy()
    assert strat.evaluate("BTC/USD", ftf_frame(), timeframe="5m") is None
    with pytest.raises(ValueError, match="positive"):
        strat.scaled_net_target(0)


def test_reverse_follow_through_bearish_reversal_has_emergency_not_technical_stop() -> None:
    candles = flat_frame(32)
    candles.loc[26, ["open", "high", "low", "close", "volume"]] = [100, 101.1, 99.9, 101, 200]
    candles.loc[27, ["open", "high", "low", "close"]] = [101, 101.4, 100.8, 101.2]
    candles.loc[28, ["open", "high", "low", "close"]] = [101.2, 101.5, 100.7, 101.0]
    candles.loc[29, ["open", "high", "low", "close"]] = [101.0, 101.2, 100.5, 100.7]
    candles.loc[30, ["open", "high", "low", "close"]] = [100.7, 101.0, 100.4, 100.6]
    candles.loc[31, ["open", "high", "low", "close"]] = [100.3, 100.4, 99.7, 99.8]
    signal = ReverseFollowThroughStrategy().evaluate("BTC/USD", candles, equity=100)
    assert signal is not None and signal.direction == "short"
    assert signal.stop_price is None
    assert signal.details["net_profit_target"] == pytest.approx(.65)
    assert signal.details["emergency_boundary_required"] is True


def test_strategy_candidate_flows_through_shared_router_before_execution() -> None:
    frame = flat_frame(25)
    frame["rsi_14"] = 50.0
    frame["bb_middle_20"] = 100.0
    frame["bb_upper_20"] = 101.0
    frame["bb_lower_20"] = 99.0
    frame.loc[24, ["open", "high", "low", "close", "rsi_14"]] = [94.4, 95.3, 94.0, 95.2, 25]
    signal = MeanReversionStrategy().evaluate("BTC/USD", frame, regime="ranging")
    assert signal is not None
    result = route_signals([signal], {
        "BTC/USD": RegimeAssessment(Regime.RANGING, None, 16, False, False, "range confirmed")
    })
    assert len(result) == 1 and result[0].signal is signal
    assert result[0].eligible is True
