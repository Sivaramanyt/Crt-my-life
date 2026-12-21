"""Safe bridge from a confirmed CRT-TBS CISD to the offline limit simulator.

This is not a signal detector or a backtest runner. Callers must provide only
fully closed 15-minute candles and must establish the upstream CRT/TBS rules.
No exchange connectivity or live-order functionality exists here.
"""
from __future__ import annotations

from typing import Sequence

from backtest_simulator import Candle as SimCandle
from backtest_simulator import PendingLimitOrder
from strategy_engine import (
    SYMBOLS,
    Candle as StrategyCandle,
    Side,
    cisd_confirmed,
    limit_entry_price,
)

CANDLE_INTERVAL_SECONDS = 15 * 60


def pending_order_from_confirmed_cisd(
    symbol: str,
    side: Side,
    model1_candle: StrategyCandle,
    cisd_candle: StrategyCandle,
    closed_candles_after_model1: Sequence[StrategyCandle],
) -> PendingLimitOrder | None:
    """Create a Model #1-open pending limit only after a valid closed CISD.

    closed_candles_after_model1 must contain every subsequent closed
    15-minute candle, in order, ending with cisd_candle. Requiring exact
    15-minute continuity prevents a setup from silently spanning a missing
    candle. The order timestamp is the CISD close timestamp; the simulator
    itself prevents fills on that creation candle.

    Returns None when CISD has not confirmed. Invalid symbols, chronology,
    gaps, or Model #1 candle colour raise ValueError.
    """
    if symbol not in SYMBOLS:
        raise ValueError("symbol is not an approved trading candidate")
    if side not in ("long", "short"):
        raise ValueError("side must be 'long' or 'short'")
    if side == "long" and not model1_candle.is_bearish:
        raise ValueError("long Model #1 must be a bearish candle")
    if side == "short" and not model1_candle.is_bullish:
        raise ValueError("short Model #1 must be a bullish candle")
    if not closed_candles_after_model1:
        raise ValueError("closed candles after Model #1 are required")
    if closed_candles_after_model1[-1] != cisd_candle:
        raise ValueError("the final subsequent candle must be the CISD candle")

    previous_time = model1_candle.time
    for candle in closed_candles_after_model1:
        if candle.time != previous_time + CANDLE_INTERVAL_SECONDS:
            raise ValueError("15-minute candle sequence contains a gap or is unordered")
        SimCandle(
            time=candle.time,
            open=candle.open,
            high=candle.high,
            low=candle.low,
            close=candle.close,
        ).validate()
        previous_time = candle.time

    SimCandle(
        time=model1_candle.time,
        open=model1_candle.open,
        high=model1_candle.high,
        low=model1_candle.low,
        close=model1_candle.close,
    ).validate()

    if not cisd_confirmed(
        cisd_candle, side, model1_candle.high, model1_candle.low
    ):
        return None

    return PendingLimitOrder(
        side=side,
        limit_price=limit_entry_price(model1_candle),
        created_at=cisd_candle.time,
    )
