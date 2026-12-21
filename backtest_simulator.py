"""Conservative, offline execution primitives for the CRT-TBS backtest.

This module has no exchange connectivity and cannot place live orders.
Callers must supply fully closed, chronologically ordered candles.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Side = Literal["long", "short"]
PENDING_EXPIRY_CANDLES = 12


@dataclass(frozen=True)
class Candle:
    """Minimal OHLC candle used by the execution simulator."""

    time: int
    open: float
    high: float
    low: float
    close: float

    def validate(self) -> None:
        values = (self.open, self.high, self.low, self.close)
        if self.time < 0 or any(not isinstance(v, (int, float)) for v in values):
            raise ValueError("Candle timestamp and OHLC values must be numeric and valid")
        if any(v != v or abs(v) == float("inf") for v in values):
            raise ValueError("Candle OHLC values must be finite")
        if self.low > min(self.open, self.close) or self.high < max(self.open, self.close):
            raise ValueError("Candle high/low do not contain open/close")
        if self.low > self.high:
            raise ValueError("Candle low cannot exceed high")


@dataclass(frozen=True)
class PendingLimitOrder:
    """A simulated Model #1 limit order created after a closed CISD candle."""

    side: Side
    limit_price: float
    created_at: int

    def __post_init__(self) -> None:
        if self.side not in ("long", "short"):
            raise ValueError("side must be 'long' or 'short'")
        if not self.limit_price > 0:
            raise ValueError("limit_price must be positive")
        if self.created_at < 0:
            raise ValueError("created_at cannot be negative")


def pending_order_expired(subsequent_closed_candles: int) -> bool:
    """Expire after 12 subsequent fully closed candles without a fill."""
    if subsequent_closed_candles < 0:
        raise ValueError("subsequent_closed_candles cannot be negative")
    return subsequent_closed_candles >= PENDING_EXPIRY_CANDLES


def limit_order_filled(order: PendingLimitOrder, candle: Candle) -> bool:
    """Apply the approved strict penetration rule to a later closed candle.

    Long/buy: low must be strictly below the limit.
    Short/sell: high must be strictly above the limit.
    A touch alone is not a fill. The order-creation candle cannot fill it.
    The simulated fill price, when true, is the order's limit price.
    """
    candle.validate()
    if candle.time <= order.created_at:
        return False
    if order.side == "long":
        return candle.low < order.limit_price
    return candle.high > order.limit_price
