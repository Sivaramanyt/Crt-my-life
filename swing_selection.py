"""Deterministic, no-lookahead swing selection for displacement checks.

For a bullish displacement select the most recent confirmed 3-candle swing
high. For bearish displacement select the most recent confirmed swing low.
The right-hand confirmation candle must close strictly before displacement.
"""
from __future__ import annotations

from typing import Sequence

from strategy_engine import Candle, Pivot, Side, confirmed_pivot


def precompute_confirmed_swings(
    candles: Sequence[Candle],
) -> tuple[tuple[Pivot | None, Pivot | None], ...]:
    """Precompute latest confirmed high/low available at every candle index.

    At displacement index i, only pivots whose right-hand confirmation candle
    closed strictly before i are included. The resulting cache is O(n) to build
    and makes repeated candidate swing selection O(1).
    """
    latest_high: Pivot | None = None
    latest_low: Pivot | None = None
    cache: list[tuple[Pivot | None, Pivot | None]] = []
    for displacement_index in range(len(candles)):
        middle_index = displacement_index - 2
        if middle_index >= 1:
            pivot = confirmed_pivot(candles, middle_index)
            if pivot is not None:
                if pivot.kind == "high":
                    latest_high = pivot
                else:
                    latest_low = pivot
        cache.append((latest_high, latest_low))
    return tuple(cache)


def select_confirmed_swing(
    candles: Sequence[Candle],
    displacement_index: int,
    side: Side,
    confirmed_swings: Sequence[tuple[Pivot | None, Pivot | None]] | None = None,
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

    if confirmed_swings is not None:
        if len(confirmed_swings) != len(candles):
            raise ValueError("confirmed swing cache must match candle segment length")
        high_pivot, low_pivot = confirmed_swings[displacement_index]
        return high_pivot if side == "long" else low_pivot

    required_kind = "high" if side == "long" else "low"
    for middle_index in range(displacement_index - 2, 0, -1):
        pivot = confirmed_pivot(candles, middle_index)
        if pivot is None:
            continue
        if pivot.kind == required_kind and pivot.confirmed_at_index < displacement_index:
            return pivot
    return None
