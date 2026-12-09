"""Strategy A: RSI and Bollinger mean reversion for ranging conditions."""

import pandas as pd

from app.intelligence.confidence_engine import ConfidenceEngine
from app.strategies.base_strategy import StrategySignal, candle_body_ratio, closed_candles, d, score, volume_ratio


class MeanReversionStrategy:
    name = "A"

    def __init__(self, engine: ConfidenceEngine | None = None, *, structure_lookback: int = 5) -> None:
        self.engine = engine or ConfidenceEngine()
        self.structure_lookback = structure_lookback

    def evaluate(self, symbol: str, candles: pd.DataFrame, *, timeframe: str = "1m",
                 regime: str = "neutral") -> StrategySignal | None:
        frame = closed_candles(candles, timeframe)
        if timeframe not in {"1m", "5m"} or len(frame) < max(21, self.structure_lookback):
            return None
        needed = {"rsi_14", "bb_middle_20", "bb_upper_20", "bb_lower_20"}
        if not needed.issubset(frame.columns):
            return None
        row = frame.iloc[-1]
        values = [float(row[x]) for x in needed]
        if not all(pd.notna(x) for x in values):
            return None
        low, high, close, open_ = map(float, (row.low, row.high, row.close, row.open))
        span = high - low
        if span <= 0:
            return None
        body = abs(close - open_)
        upper_wick, lower_wick = high - max(open_, close), min(open_, close) - low
        close_position = (close - low) / span
        bullish_reversal = close > open_ and (close_position >= .5 or (lower_wick >= 2 * max(body, 1e-12) and upper_wick <= body))
        bearish_reversal = close < open_ and (close_position <= .5 or (upper_wick >= 2 * max(body, 1e-12) and lower_wick <= body))
        rsi, middle, upper, lower = (float(row[x]) for x in ("rsi_14", "bb_middle_20", "bb_upper_20", "bb_lower_20"))

        direction: str | None = None
        if regime == "ranging" and close < lower and rsi < 30 and bullish_reversal:
            direction = "long"
        elif regime == "ranging" and close > upper and rsi > 70 and bearish_reversal:
            direction = "short"
        if direction is None:
            return None

        recent = frame.iloc[-self.structure_lookback:]
        if direction == "long":
            stop = float(recent.low.min())
            risk = close - stop
            if risk <= 0:
                return None
            # Target the middle band when it lies ahead; otherwise use 1.5R.
            target = middle if middle > close else close + 1.5 * risk
            extension = (lower - close) / max(float(row.get("atr_14", span)), 1e-12)
            rsi_factor = max(0.0, min(1.0, (30 - rsi) / 15))
            reversal_factor = min(1.0, close_position / .8)
        else:
            stop = float(recent.high.max())
            risk = stop - close
            if risk <= 0:
                return None
            target = middle if middle < close else close - 1.5 * risk
            extension = (close - upper) / max(float(row.get("atr_14", span)), 1e-12)
            rsi_factor = max(0.0, min(1.0, (rsi - 70) / 15))
            reversal_factor = min(1.0, (1 - close_position) / .8)
        if (direction == "long" and not close < target) or (direction == "short" and not target < close):
            return None
        vol = volume_ratio(frame)
        factors = {
            "band_extension": max(0.0, min(1.0, extension / .5)),
            "rsi_extreme": rsi_factor,
            "reversal_candle": reversal_factor,
            "volume": min(1.0, vol / 1.5),
            "regime_fit": 1.0,
        }
        return StrategySignal(self.name, symbol, direction, timeframe, score(self.engine, self.name, factors),
                              d(close), "next_bar_open", d(stop), d(target), factors,
                              {"target_mode": "middle_band" if target == middle else "fixed_1_5R",
                               "rsi_14": rsi, "bb_middle_20": middle, "volume_ratio": vol,
                               "minimum_net_profit": 2.0})
