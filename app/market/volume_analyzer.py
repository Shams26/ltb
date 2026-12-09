"""Volume confirmation and activity filters."""

from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True, slots=True)
class VolumeAssessment:
    sufficient: bool
    spike: bool
    ratio: float | None
    reason: str


def assess_volume(candles: pd.DataFrame, *, minimum_ratio: float = 0.8, spike_ratio: float = 1.8) -> VolumeAssessment:
    """Compare the last closed candle's volume with the prior 20-candle mean."""
    if not 0 < minimum_ratio <= spike_ratio:
        raise ValueError("Volume thresholds must be positive and spike_ratio >= minimum_ratio")
    if "volume" not in candles or len(candles) < 21:
        return VolumeAssessment(False, False, None, "insufficient_history")
    values = pd.to_numeric(candles["volume"], errors="coerce")
    baseline_values = values.iloc[-21:-1]
    baseline = float(baseline_values.mean())
    latest = float(values.iloc[-1])
    if not pd.notna(baseline) or not pd.notna(latest) or baseline <= 0:
        return VolumeAssessment(False, False, None, "invalid_or_zero_volume_baseline")
    ratio = latest / baseline
    return VolumeAssessment(ratio >= minimum_ratio, ratio >= spike_ratio, ratio, "ok" if ratio >= minimum_ratio else "below_minimum")
