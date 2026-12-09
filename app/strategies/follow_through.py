"""Strategy C: impulse, controlled retracement and continuation breakout."""

import pandas as pd

from app.intelligence.confidence_engine import ConfidenceEngine
from app.strategies.base_strategy import StrategySignal, candle_body_ratio, closed_candles, d, score, volume_ratio


class FollowThroughStrategy:
    name = "C"

    def __init__(self, engine: ConfidenceEngine | None = None, *, target_fraction: float = .0065,
                 impulse_multiple: float = 1.8, volume_minimum: float = 1.3) -> None:
        if target_fraction <= 0 or impulse_multiple <= 0 or volume_minimum <= 0:
            raise ValueError("Follow-through parameters must be positive")
        self.engine = engine or ConfidenceEngine()
        self.target_fraction = target_fraction
        self.impulse_multiple = impulse_multiple
        self.volume_minimum = volume_minimum

    def scaled_net_target(self, equity: float) -> float:
        if equity <= 0:
            raise ValueError("Equity must be positive")
        return max(.65, equity * self.target_fraction)

    def evaluate(self, symbol: str, candles: pd.DataFrame, *, timeframe: str = "1m",
                 equity: float = 100, expected_round_trip_cost: float = 0.0) -> StrategySignal | None:
        frame = closed_candles(candles, timeframe)
        if timeframe != "1m" or len(frame) < 26 or equity <= 0 or expected_round_trip_cost < 0:
            return None
        # The final candle confirms the break; 1–3 candles immediately before it are the pullback.
        confirmation = frame.iloc[-1]
        average_body = (frame.close - frame.open).abs().iloc[-20:-1].mean()
        if average_body <= 0:
            return None
        for impulse_index in range(len(frame) - 5, len(frame) - 2):
            impulse = frame.iloc[impulse_index]
            pullback = frame.iloc[impulse_index + 1:-1]
            if not 1 <= len(pullback) <= 3:
                continue
            body = abs(float(impulse.close) - float(impulse.open))
            ratio = body / float(average_body)
            vol_ratio = volume_ratio(frame, impulse_index)
            if ratio < self.impulse_multiple or vol_ratio < self.volume_minimum:
                continue
            if float(impulse.close) > float(impulse.open):
                direction = "long"
                protected = float(impulse.low)
                pullback_extreme = float(pullback.low.min())
                retrace = float(impulse.high) - pullback_extreme
                local_extreme = float(pullback.high.max())
                broke = float(confirmation.close) > local_extreme and float(confirmation.close) > float(confirmation.open)
                protected_distance = pullback_extreme - protected
                breakout_distance = float(confirmation.close) - local_extreme
            elif float(impulse.close) < float(impulse.open):
                direction = "short"
                protected = float(impulse.high)
                pullback_extreme = float(pullback.high.max())
                retrace = pullback_extreme - float(impulse.low)
                local_extreme = float(pullback.low.min())
                broke = float(confirmation.close) < local_extreme and float(confirmation.close) < float(confirmation.open)
                protected_distance = protected - pullback_extreme
                breakout_distance = local_extreme - float(confirmation.close)
            else:
                continue
            if ((direction == "long" and pullback_extreme <= protected) or
                (direction == "short" and pullback_extreme >= protected) or
                retrace > max(body * .9, float(impulse.high - impulse.low)) or not broke):
                continue
            confirmation_strength = candle_body_ratio(confirmation)
            if confirmation_strength < .55:
                continue
            pullback_depth = retrace / max(body, 1e-12)
            factors = {
                "impulse": min(1.0, ratio / (self.impulse_multiple * 1.5)),
                "volume": min(1.0, vol_ratio / (self.volume_minimum * 1.5)),
                "controlled_pullback": max(0.0, min(1.0, 1.0 - pullback_depth / 1.5)),
                "protected_structure": min(1.0, protected_distance / max(body * .25, 1e-12)),
                "breakout": min(1.0, breakout_distance / max(body * .2, 1e-12)),
                "confirmation_candle": min(1.0, confirmation_strength / .8),
            }
            target_net = self.scaled_net_target(equity)
            return StrategySignal(self.name, symbol, direction, "1m", score(self.engine, self.name, factors),
                                  d(float(confirmation.close)), "confirmation_close", None, None, factors,
                                  {"protected_impulse_level": protected, "pullback_break_level": local_extreme,
                                   "net_profit_target": target_net,
                                   "gross_profit_target": target_net + expected_round_trip_cost,
                                   "estimated_round_trip_cost": expected_round_trip_cost,
                                   "cost_estimate_required_before_execution": True,
                                   "net_target_scales_with_equity": True,
                                   "emergency_boundary_required": True, "technical_stop_used": False})
        return None
