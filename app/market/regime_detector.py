"""Conservative regime classification with squeeze-aware breakout handling."""

from dataclasses import dataclass
from enum import StrEnum

import pandas as pd


class Regime(StrEnum):
    RANGING = "ranging"
    TRENDING = "trending"
    NEUTRAL = "neutral"


@dataclass(frozen=True, slots=True)
class RegimeAssessment:
    regime: Regime
    direction: str | None
    adx: float
    squeeze: bool
    structural_breakout: bool
    reason: str


def detect_regime(candles: pd.DataFrame, *, adx: float, bb_width: float,
                  squeeze_percentile: float = 0.2, structure_lookback: int = 20,
                  ranging_adx: float = 20.0, trending_adx: float = 25.0) -> RegimeAssessment:
    """Classify from ADX plus a close beyond prior structure; squeeze alone is neutral."""
    if not (0 < ranging_adx < trending_adx) or not (0 < squeeze_percentile <= 1):
        raise ValueError("Invalid regime thresholds")
    if adx < 0 or bb_width < 0:
        raise ValueError("ADX and Bollinger width must be non-negative")
    if len(candles) < max(structure_lookback + 1, 21):
        return RegimeAssessment(Regime.NEUTRAL, None, adx, False, False, "insufficient_history")
    widths = pd.to_numeric(candles["bb_width"], errors="coerce") if "bb_width" in candles else None
    squeeze = bool(widths is not None and len(widths.dropna()) >= 20 and bb_width <= widths.dropna().quantile(squeeze_percentile))
    prior = candles.iloc[-structure_lookback - 1:-1]
    last = candles.iloc[-1]
    up_break = float(last["close"]) > float(prior["high"].max())
    down_break = float(last["close"]) < float(prior["low"].min())
    structural = up_break or down_break
    direction = "long" if up_break else "short" if down_break else None
    if adx > trending_adx and structural:
        return RegimeAssessment(Regime.TRENDING, direction, adx, squeeze, True, "adx_and_structure_confirmed")
    if adx < ranging_adx and not structural and not squeeze:
        return RegimeAssessment(Regime.RANGING, None, adx, False, False, "low_adx_without_breakout_or_squeeze")
    reason = "squeeze_waiting_for_breakout" if squeeze and not structural else "neutral_adx_or_unconfirmed_structure"
    return RegimeAssessment(Regime.NEUTRAL, direction if structural else None, adx, squeeze, structural, reason)
