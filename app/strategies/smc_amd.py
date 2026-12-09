"""Strategy B: 5m AMD/liquidity context with 1m structure confirmation."""

from dataclasses import dataclass

import pandas as pd

from app.intelligence.confidence_engine import ConfidenceEngine
from app.strategies.base_strategy import StrategySignal, candle_body_ratio, closed_candles, d, score, volume_ratio


@dataclass(frozen=True, slots=True)
class PointOfInterest:
    direction: str
    low: float
    high: float
    kind: str
    origin_index: int


class SmcAmdStrategy:
    name = "B"

    def __init__(self, engine: ConfidenceEngine | None = None, *, range_lookback: int = 12,
                 range_max_fraction: float = .004, sweep_volume_minimum: float = 1.8,
                 swing_lookback: int = 5) -> None:
        if range_lookback < 5 or range_max_fraction <= 0 or sweep_volume_minimum <= 0 or swing_lookback < 2:
            raise ValueError("SMC/AMD parameters are invalid")
        self.engine = engine or ConfidenceEngine()
        self.range_lookback = range_lookback
        self.range_max_fraction = range_max_fraction
        self.sweep_volume_minimum = sweep_volume_minimum
        self.swing_lookback = swing_lookback

    def _find_sweep(self, frame: pd.DataFrame) -> tuple[int, str, float, float, float] | None:
        first = max(self.range_lookback, len(frame) - 18)
        for index in range(first, len(frame) - 2):
            prior = frame.iloc[index - self.range_lookback:index]
            bar = frame.iloc[index]
            range_high, range_low = float(prior.high.max()), float(prior.low.min())
            midpoint = float(prior.close.mean())
            if midpoint <= 0 or (range_high - range_low) / midpoint > self.range_max_fraction:
                continue
            ratio = volume_ratio(frame, index=index, lookback=20)
            if ratio < self.sweep_volume_minimum:
                continue
            if float(bar.low) < range_low and float(bar.close) > range_low:
                return index, "long", range_low, range_high, ratio
            if float(bar.high) > range_high and float(bar.close) < range_high:
                return index, "short", range_low, range_high, ratio
        return None

    def _find_poi(self, frame: pd.DataFrame, direction: str, after: int) -> PointOfInterest | None:
        # Fair value gap: first candle's high/low does not overlap the third candle's range.
        for index in range(len(frame) - 1, after + 1, -1):
            first, third = frame.iloc[index - 2], frame.iloc[index]
            if direction == "long" and float(first.high) < float(third.low):
                return PointOfInterest(direction, float(first.high), float(third.low), "fvg", index)
            if direction == "short" and float(first.low) > float(third.high):
                return PointOfInterest(direction, float(third.high), float(first.low), "fvg", index)
        # Fallback OB: last opposing candle before a strong displacement that breaks local structure.
        for index in range(len(frame) - 1, max(after + 1, 3), -1):
            bar = frame.iloc[index]
            prior = frame.iloc[max(after, index - self.swing_lookback):index]
            if not len(prior) or candle_body_ratio(bar) < .65:
                continue
            bullish = direction == "long" and float(bar.close) > float(bar.open) and float(bar.close) > float(prior.high.max())
            bearish = direction == "short" and float(bar.close) < float(bar.open) and float(bar.close) < float(prior.low.min())
            if not (bullish or bearish):
                continue
            for opposing in range(index - 1, max(after, index - 4), -1):
                candle = frame.iloc[opposing]
                if (direction == "long" and float(candle.close) < float(candle.open)) or (direction == "short" and float(candle.close) > float(candle.open)):
                    return PointOfInterest(direction, float(candle.low), float(candle.high), "order_block", opposing)
        return None

    def evaluate(self, symbol: str, candles_5m: pd.DataFrame, *, candles_1m: pd.DataFrame,
                 regime: str = "neutral") -> StrategySignal | None:
        five = closed_candles(candles_5m, "5m")
        one = closed_candles(candles_1m, "1m")
        if regime != "trending" or len(five) < self.range_lookback + 23 or len(one) < self.swing_lookback + 2:
            return None
        sweep = self._find_sweep(five)
        if sweep is None:
            return None
        sweep_index, direction, range_low, range_high, spike_ratio = sweep
        poi = self._find_poi(five, direction, sweep_index)
        if poi is None:
            return None
        current = one.iloc[-1]
        touched = float(current.low) <= poi.high and float(current.high) >= poi.low
        swing = one.iloc[-self.swing_lookback - 1:-1]
        body_ratio = candle_body_ratio(current)
        if direction == "long":
            mss = float(current.close) > float(swing.high.max()) and float(current.close) > float(current.open)
            stop = min(poi.low, float(five.iloc[sweep_index].low))
            liquidity = five.iloc[sweep_index + 1:-1]
            target = float(liquidity.high.max()) if len(liquidity) and float(liquidity.high.max()) > float(current.close) else None
            structure_factor = (float(current.close) - float(swing.high.max())) / max(float(current.high - current.low) * .25, 1e-12)
        else:
            mss = float(current.close) < float(swing.low.min()) and float(current.close) < float(current.open)
            stop = max(poi.high, float(five.iloc[sweep_index].high))
            liquidity = five.iloc[sweep_index + 1:-1]
            target = float(liquidity.low.min()) if len(liquidity) and float(liquidity.low.min()) < float(current.close) else None
            structure_factor = (float(swing.low.min()) - float(current.close)) / max(float(current.high - current.low) * .25, 1e-12)
        if not touched or not mss or body_ratio < .6 or target is None or (direction == "long" and stop >= float(current.close)) or (direction == "short" and stop <= float(current.close)):
            return None
        factors = {
            "accumulation": 1.0,
            "liquidity_sweep": min(1.0, abs(float(five.iloc[sweep_index].low) - range_low if direction == "long" else float(five.iloc[sweep_index].high) - range_high) / max((range_high - range_low) * .15, 1e-12)),
            "volume_spike": min(1.0, spike_ratio / (self.sweep_volume_minimum * 1.5)),
            "valid_poi": 1.0 if poi.kind in {"fvg", "order_block"} else 0.0,
            "mss": min(1.0, structure_factor),
            "confirmation_candle": min(1.0, body_ratio / .85),
        }
        return StrategySignal(self.name, symbol, direction, "1m", score(self.engine, self.name, factors),
                              d(float(current.close)), "confirmation_close", d(stop), d(target), factors,
                              {"poi_kind": poi.kind, "poi_low": poi.low, "poi_high": poi.high,
                               "poi_origin_index": poi.origin_index, "accumulation_low": range_low,
                               "accumulation_high": range_high, "sweep_index": sweep_index,
                               "sweep_volume_ratio": spike_ratio, "entry_confirmation": "MSS",
                               "minimum_net_profit": 2.0})
