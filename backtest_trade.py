"""Conservative risk geometry for a filled CRT-TBS limit entry.

This module computes per-unit price levels only. It deliberately does not
calculate contract quantity, fees, or USD P&L; Delta product specifications
must be verified before those calculations are safe.
"""
from __future__ import annotations

from dataclasses import dataclass

from backtest_simulator import Candle as SimCandle, PendingLimitOrder, limit_order_filled
from strategy_engine import Candle as StrategyCandle, Side, stop_loss_price, target_price


@dataclass(frozen=True)
class FilledTradeLevels:
    """Entry, stop, and 3R target for one simulated filled order."""

    side: Side
    filled_at: int
    entry_price: float
    stop_price: float
    target_price: float
    risk_per_unit: float


def build_filled_trade_levels(
    order: PendingLimitOrder,
    fill_candle: SimCandle,
    model1_candle: StrategyCandle,
) -> FilledTradeLevels | None:
    """Return trade price levels only when a later candle strictly fills order.

    The conservative fill is at the limit price. Model #1 open must equal the
    order limit. Stop is beyond the Model #1 wick by 0.05% of entry and target
    is exactly 3R. Returns None for an unfilled candle. This function does not
    size contracts or infer product multipliers.
    """
    fill_candle.validate()
    if order.side == "long" and not model1_candle.is_bearish:
        raise ValueError("long Model #1 must be bearish")
    if order.side == "short" and not model1_candle.is_bullish:
        raise ValueError("short Model #1 must be bullish")
    if model1_candle.open != order.limit_price:
        raise ValueError("order limit must equal Model #1 open")

    if not limit_order_filled(order, fill_candle):
        return None

    entry = order.limit_price
    stop = stop_loss_price(
        order.side, entry, model1_candle.high, model1_candle.low
    )
    if (order.side == "long" and stop >= entry) or (
        order.side == "short" and stop <= entry
    ):
        raise ValueError("computed stop is not on the protective side of entry")

    target = target_price(entry, stop, order.side)
    return FilledTradeLevels(
        side=order.side,
        filled_at=fill_candle.time,
        entry_price=entry,
        stop_price=stop,
        target_price=target,
        risk_per_unit=abs(entry - stop),
    )
