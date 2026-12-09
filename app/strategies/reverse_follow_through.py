"""Strategy D: failed continuation followed by an opposing structural break."""

import pandas as pd

from app.intelligence.confidence_engine import ConfidenceEngine
from app.strategies.base_strategy import StrategySignal, candle_body_ratio, closed_candles, d, score, volume_ratio


class ReverseFollowThroughStrategy:
    name = "D"

    def __init__(self, engine: ConfidenceEngine | None = None, *, target_fraction: float = .0065,
                 impulse_multiple: float = 1.8, volume_minimum: float = 1.3, swing_lookback: int = 5) -> None:
        if min(target_fraction, impulse_multiple, volume_minimum) <= 0 or swing_lookback < 2:
            raise ValueError("Reverse follow-through parameters are invalid")
        self.engine = engine or ConfidenceEngine()
        self.target_fraction = target_fraction
        self.impulse_multiple = impulse_multiple
        self.volume_minimum = volume_minimum
        self.swing_lookback = swing_lookback

    def evaluate(self, symbol: str, candles: pd.DataFrame, *, timeframe: str = "1m",
                 equity: float = 100, expected_round_trip_cost: float = 0.0) -> StrategySignal | None:
        frame = closed_candles(candles, timeframe)
        if timeframe != "1m" or len(frame) < max(26, self.swing_lookback + 22) or equity <= 0 or expected_round_trip_cost < 0:
            return None
        confirmation = frame.iloc[-1]
        average_body = (frame.close - frame.open).abs().iloc[-20:-1].mean()
        if average_body <= 0:
            return None
        swing = frame.iloc[-self.swing_lookback - 1:-1]
        swing_high, swing_low = float(swing.high.max()), float(swing.low.min())
        for impulse_index in range(len(frame) - 6, len(frame) - 3):
            impulse = frame.iloc[impulse_index]
            attempt = frame.iloc[impulse_index + 1:-1]
            if not 2 <= len(attempt) <= 4:
                continue
            body = abs(float(impulse.close) - float(impulse.open))
            impulse_ratio = body / float(average_body)
            vol_ratio = volume_ratio(frame, impulse_index)
            if impulse_ratio < self.impulse_multiple or vol_ratio < self.volume_minimum:
                continue
            impulse_up = float(impulse.close) > float(impulse.open)
            impulse_down = float(impulse.close) < float(impulse.open)
            if impulse_up:
                failed = float(attempt.high.max()) > float(impulse.high) and float(attempt.close.iloc[-1]) < float(impulse.high)
                rejected = float(attempt.close.iloc[-1]) < float(attempt.open.iloc[-1])
                broken = float(confirmation.close) < swing_low
                direction = "short"
                resume = float(confirmation.close) > float(impulse.high)
            elif impulse_down:
                failed = float(attempt.low.min()) < float(impulse.low) and float(attempt.close.iloc[-1]) > float(impulse.low)
                rejected = float(attempt.close.iloc[-1]) > float(attempt.open.iloc[-1])
                broken = float(confirmation.close) > swing_high
                direction = "long"
                resume = float(confirmation.close) < float(impulse.low)
            else:
                continue
            strength = candle_body_ratio(confirmation)
            confirmation_direction = (float(confirmation.close) < float(confirmation.open)) if direction == "short" else (float(confirmation.close) > float(confirmation.open))
            if not (failed and rejected and broken and not resume and confirmation_direction and strength >= .6):
                continue
            factors = {
                "impulse": min(1.0, impulse_ratio / (self.impulse_multiple * 1.5)),
                "failed_continuation": 1.0,
                "rejection": min(1.0, abs(float(attempt.close.iloc[-1]) - float(attempt.open.iloc[-1])) / max(body * .5, 1e-12)),
                "structure_break": min(1.0, (swing_low - float(confirmation.close) if direction == "short" else float(confirmation.close) - swing_high) / max(body * .2, 1e-12)),
                "volume": min(1.0, vol_ratio / (self.volume_minimum * 1.5)),
                "confirmation_candle": min(1.0, strength / .85),
            }
            return StrategySignal(self.name, symbol, direction, "1m", score(self.engine, self.name, factors),
                                  d(float(confirmation.close)), "confirmation_close", None, None, factors,
                                  {"broken_swing_high": swing_high, "broken_swing_low": swing_low,
                                   "net_profit_target": max(.65, equity * self.target_fraction),
                                   "gross_profit_target": max(.65, equity * self.target_fraction) + expected_round_trip_cost,
                                   "estimated_round_trip_cost": expected_round_trip_cost,
                                   "cost_estimate_required_before_execution": True,
                                   "net_target_scales_with_equity": True,
                                   "emergency_boundary_required": True, "technical_stop_used": False})
        return None
