"""Strategy eligibility routing with conflict and duplicate prevention."""

from dataclasses import dataclass

from app.market.regime_detector import Regime, RegimeAssessment
from app.strategies.base_strategy import StrategySignal


@dataclass(frozen=True, slots=True)
class CandidateSignal:
    strategy: str
    symbol: str
    direction: str
    timeframe: str
    setup_quality: int
    conditions_met: bool = True


@dataclass(frozen=True, slots=True)
class RoutedSignal:
    signal: CandidateSignal | StrategySignal
    eligible: bool
    reason: str


def route_signals(candidates: list[CandidateSignal | StrategySignal], regimes: dict[str, RegimeAssessment], *,
                  min_quality: int = 80, open_positions: list[tuple[str, str]] | None = None) -> list[RoutedSignal]:
    """Return an auditable decision for each candidate, preserving input order.

    Position tuples are `(symbol, direction)`. A/B are mutually exclusive per
    instrument; C/D remain independently eligible subject to shared conflicts.
    """
    if not 0 <= min_quality <= 100:
        raise ValueError("min_quality must be between 0 and 100")
    open_positions = open_positions or []
    results: list[RoutedSignal] = []
    seen: set[tuple[str, str, str]] = set()
    selected_ab: set[str] = set()
    occupied: dict[str, str] = {symbol: direction for symbol, direction in open_positions}
    for signal in candidates:
        strategy = signal.strategy.upper()
        key = (signal.symbol, strategy, signal.direction)
        assessment = regimes.get(signal.symbol)
        reason = "eligible"
        if not getattr(signal, "conditions_met", True):
            reason = "strategy_conditions_not_met"
        elif signal.timeframe not in {"1m", "5m"}:
            reason = "unsupported_timeframe"
        elif signal.setup_quality < min_quality:
            reason = "below_setup_quality_threshold"
        elif assessment is None:
            reason = "missing_regime_assessment"
        elif key in seen:
            reason = "duplicate_candidate"
        elif strategy in {"A", "B"} and signal.symbol in selected_ab:
            reason = "strategy_a_b_mutual_exclusion"
        elif strategy == "A" and assessment.regime != Regime.RANGING:
            reason = "mean_reversion_requires_ranging_regime"
        elif strategy == "B" and assessment.regime != Regime.TRENDING:
            reason = "smc_requires_confirmed_trend"
        elif signal.symbol in occupied:
            reason = "position_conflict_same_direction" if occupied[signal.symbol] == signal.direction else "opposing_position_conflict"
        elif strategy in {"C", "D"} and assessment.regime == Regime.NEUTRAL:
            reason = "neutral_regime_blocks_entries"
        seen.add(key)
        if reason == "eligible":
            occupied[signal.symbol] = signal.direction
            if strategy in {"A", "B"}:
                selected_ab.add(signal.symbol)
        results.append(RoutedSignal(signal, reason == "eligible", reason))
    return results
