"""Deterministic, no-lookahead swing selection for displacement checks.

For a bullish displacement select the most recent confirmed 3-candle swing
high. For bearish displacement select the most recent confirmed swing low.
The right-hand confirmation candle must close strictly before displacement.
"""
from __future__ import annotations

from typing import Sequence

from strategy_engine import Candle, Pivot, Side, confirmed_pivot


def select_confirmed_swing(
    candles: Sequence[Candle],
    displacement_index: int,
    side: Side,
) -> Pivot | None:
    """Return the latest eligible swing high/low before displacement.

    Pivot ties are resolved by recency: scan from newest to oldest and return
    the first strict pivot whose right-hand candle is closed before the
    displacement candle. A pivot confirmed on the displacement candle itself
    is excluded because the rule requires a previously confirmed swing.
    """
    if side not in ("long", "short"):
        raise ValueError("side must be 'long' or 'short'")
    if not isinstance(displacement_index, int) or isinstance(displacement_index, bool):
        raise ValueError("displacement_index must be an integer")
    if displacement_index < 0 or displacement_index >= len(candles):
        raise ValueError("displacement_index is outside the candle sequence")

    required_kind = "high" if side == "long" else "low"
    for middle_index in range(displacement_index - 2, 0, -1):
        pivot = confirmed_pivot(candles, middle_index)
        if pivot is None:
            continue
        if pivot.kind == required_kind and pivot.confirmed_at_index < displacement_index:
            return pivot
    return None
