"""Setup-quality scoring. Scores are not win probabilities."""

import math

WEIGHTS: dict[str, dict[str, float]] = {
    "A": {"band_extension": .25, "rsi_extreme": .20, "reversal_candle": .25, "volume": .10, "regime_fit": .20},
    "B": {"accumulation": .15, "liquidity_sweep": .20, "volume_spike": .20, "valid_poi": .15, "mss": .20, "confirmation_candle": .10},
    "C": {"impulse": .20, "volume": .15, "controlled_pullback": .20, "protected_structure": .15, "breakout": .20, "confirmation_candle": .10},
    "D": {"impulse": .15, "failed_continuation": .20, "rejection": .15, "structure_break": .20, "volume": .15, "confirmation_candle": .15},
}


class ConfidenceEngine:
    """Combine bounded setup factors into a 0–100 setup-quality score."""

    def score(self, strategy: str, factors: dict[str, float]) -> int:
        """Missing factors score zero; invalid or incomplete factors fail closed."""
        key = strategy.upper()
        if key not in WEIGHTS:
            raise ValueError(f"Unknown strategy: {strategy}")
        weights = WEIGHTS[key]
        if set(factors) != set(weights):
            missing, extra = sorted(set(weights) - set(factors)), sorted(set(factors) - set(weights))
            raise ValueError(f"Factor mismatch (missing={missing}, extra={extra})")
        if any(not math.isfinite(float(v)) or not 0 <= float(v) <= 1 for v in factors.values()):
            raise ValueError("Setup factors must be finite values between 0 and 1")
        return round(100 * sum(weights[k] * float(factors[k]) for k in weights))
