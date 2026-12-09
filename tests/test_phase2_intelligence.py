import numpy as np
import pandas as pd

from app.intelligence.signal_router import CandidateSignal, route_signals
from app.market.regime_detector import Regime, RegimeAssessment, detect_regime
from app.market.indicators import calculate_indicators, latest_snapshot
from app.market.volume_analyzer import assess_volume


def sample_candles(count: int = 100) -> pd.DataFrame:
    close = np.linspace(100.0, 105.0, count)
    return pd.DataFrame({"open": close - 0.05, "high": close + 0.2, "low": close - 0.2,
                         "close": close, "volume": np.full(count, 100.0)})


def test_indicators_produce_finite_latest_snapshot() -> None:
    result = calculate_indicators(sample_candles())
    snapshot = latest_snapshot(result)
    assert 0 <= snapshot.rsi_14 <= 100
    assert snapshot.bb_lower_20 < snapshot.bb_middle_20 < snapshot.bb_upper_20
    assert snapshot.atr_14 > 0


def test_indicator_rejects_missing_columns_and_unsorted_index() -> None:
    try:
        calculate_indicators(pd.DataFrame({"close": [1]}))
        assert False
    except ValueError as exc:
        assert "Missing candle" in str(exc)
    candles = sample_candles().iloc[::-1]
    try:
        calculate_indicators(candles)
        assert False
    except ValueError as exc:
        assert "chronologically" in str(exc)


def test_volume_spike_uses_previous_closed_candles_as_baseline() -> None:
    candles = sample_candles(25)
    candles.loc[24, "volume"] = 250
    assessment = assess_volume(candles)
    assert assessment.sufficient and assessment.spike
    assert assessment.ratio == 2.5


def test_squeeze_does_not_auto_classify_as_range() -> None:
    candles = sample_candles(40)
    candles["bb_width"] = np.linspace(0.03, 0.01, 40)
    assessment = detect_regime(candles, adx=15, bb_width=0.01)
    assert assessment.regime == Regime.NEUTRAL
    assert assessment.squeeze


def test_route_enforces_regime_threshold_conflicts_and_duplicates() -> None:
    regimes = {
        "BTC/USD": RegimeAssessment(Regime.RANGING, None, 15, False, False, "test"),
        "ETH/USD": RegimeAssessment(Regime.TRENDING, "long", 30, False, True, "test"),
    }
    routed = route_signals([
        CandidateSignal("A", "BTC/USD", "long", "1m", 84),
        CandidateSignal("B", "BTC/USD", "long", "5m", 90),
        CandidateSignal("A", "BTC/USD", "long", "1m", 84),
        CandidateSignal("B", "ETH/USD", "long", "5m", 85),
        CandidateSignal("C", "ETH/USD", "long", "1m", 85),
        CandidateSignal("D", "ETH/USD", "short", "1m", 95),
    ], regimes)
    assert [item.eligible for item in routed] == [True, False, False, True, False, False]
    assert routed[1].reason == "strategy_a_b_mutual_exclusion"
    assert routed[2].reason == "duplicate_candidate"


def test_router_fails_closed_for_low_score_open_conflict_and_invalid_timeframe() -> None:
    regime = {"BTC/USD": RegimeAssessment(Regime.RANGING, None, 15, False, False, "test")}
    routed = route_signals([
        CandidateSignal("A", "BTC/USD", "long", "1m", 79),
        CandidateSignal("C", "BTC/USD", "long", "1m", 90),
        CandidateSignal("C", "ETH/USD", "long", "15m", 90),
    ], regime, open_positions=[("BTC/USD", "long")])
    assert all(not item.eligible for item in routed)
