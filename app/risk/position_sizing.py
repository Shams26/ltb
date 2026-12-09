"""Fee-aware, slippage-aware size calculation for technical and emergency-risk setups."""

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class PositionSize:
    quantity: Decimal
    notional: Decimal
    risk_budget: Decimal
    estimated_round_trip_cost: Decimal
    modeled_loss_at_boundary: Decimal
    emergency_boundary_only: bool


def calculate_position_size(*, equity: Decimal, entry_price: Decimal, risk_fraction: Decimal,
                            fee_rate_per_side: Decimal, slippage_rate_per_side: Decimal,
                            spread_fraction: Decimal = Decimal("0"),
                            stop_price: Decimal | None, emergency_adverse_fraction: Decimal = Decimal("0.01"),
                            exposure_room: Decimal | None = None) -> PositionSize:
    """Size to the smaller of the planned risk budget and remaining exposure room.

    For C/D, `stop_price` is None. The configurable adverse move is a sizing
    assumption for an emergency loss trigger, never a technical stop or loss guarantee.
    """
    if min(equity, entry_price, risk_fraction) <= 0:
        raise ValueError("Equity, entry price and risk fraction must be positive")
    if not 0 <= risk_fraction <= Decimal("0.01"):
        raise ValueError("Per-position planned risk cannot exceed 1%")
    if min(fee_rate_per_side, slippage_rate_per_side, spread_fraction) < 0 or not 0 < emergency_adverse_fraction <= Decimal("0.25"):
        raise ValueError("Fee, slippage, or emergency movement parameter is invalid")
    if exposure_room is not None and exposure_room <= 0:
        raise ValueError("No portfolio exposure room remains")
    risk_budget = equity * risk_fraction
    round_trip_cost_per_unit = entry_price * (2 * (fee_rate_per_side + slippage_rate_per_side) + spread_fraction)
    if stop_price is None:
        adverse_per_unit = entry_price * emergency_adverse_fraction
        boundary_only = True
    else:
        adverse_per_unit = abs(entry_price - stop_price)
        if adverse_per_unit == 0:
            raise ValueError("Technical stop must differ from entry price")
        boundary_only = False
    total_risk_per_unit = adverse_per_unit + round_trip_cost_per_unit
    quantity = risk_budget / total_risk_per_unit
    if exposure_room is not None:
        quantity = min(quantity, exposure_room / entry_price)
    notional = quantity * entry_price
    costs = quantity * round_trip_cost_per_unit
    modeled_loss = quantity * adverse_per_unit + costs
    return PositionSize(quantity, notional, risk_budget, costs, modeled_loss, boundary_only)
