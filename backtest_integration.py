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



def pending_order_from_cisd_event(
    symbol: str,
    candles: Sequence[StrategyCandle],
    model1_event,
    cisd_event,
) -> PendingLimitOrder:
    """Bridge validated Model #1/CISD detector events into the limit simulator.

    The event indices must refer to this exact contiguous 15M candle segment.
    Only the candles after Model #1 through the confirmed CISD candle are passed
    to the existing adapter. The returned order is created at the CISD close
    timestamp and remains subject to strict later-candle penetration and the
    simulator's 12-candle expiry rule.
    """
    # Local imports avoid coupling the lower-level adapter to detector modules
    # during module initialization.
    from cisd_detector import CISDEvent
    from model1_detector import Model1Event

    if not isinstance(model1_event, Model1Event):
        raise ValueError("model1_event must be a Model1Event")
    if not isinstance(cisd_event, CISDEvent):
        raise ValueError("cisd_event must be a CISDEvent")
    if not candles:
        raise ValueError("closed candle segment is required")

    model1_index = model1_event.model1_index
    displacement_index = model1_event.displacement_index
    cisd_index = cisd_event.cisd_index
    for label, index in (
        ("Model #1", model1_index),
        ("displacement", displacement_index),
        ("CISD", cisd_index),
    ):
        if isinstance(index, bool) or not isinstance(index, int):
            raise ValueError(f"{label} index must be an integer")
        if not 0 <= index < len(candles):
            raise ValueError(f"{label} index is outside the supplied segment")

    if not model1_index < displacement_index < cisd_index:
        raise ValueError("Model #1, displacement, and CISD chronology is invalid")
    if cisd_event.side != model1_event.side:
        raise ValueError("CISD side does not match Model #1 side")
    if cisd_event.model1_index != model1_index:
        raise ValueError("CISD event Model #1 index does not match")
    if cisd_event.displacement_index != displacement_index:
        raise ValueError("CISD event displacement index does not match")
    if candles[model1_index] != model1_event.model1_candle:
        raise ValueError("Model #1 event does not match the supplied candle segment")
    if candles[displacement_index].time != model1_event.displacement_time:
        raise ValueError("displacement event does not match the supplied candle segment")

    cisd_candle = candles[cisd_index]
    if cisd_candle.time != cisd_event.cisd_time:
        raise ValueError("CISD event timestamp does not match the supplied candle segment")
    if cisd_event.model1_high != model1_event.model1_candle.high:
        raise ValueError("CISD Model #1 high does not match the detector event")
    if cisd_event.model1_low != model1_event.model1_candle.low:
        raise ValueError("CISD Model #1 low does not match the detector event")

    return pending_order_from_confirmed_cisd(
        symbol=symbol,
        side=model1_event.side,
        model1_candle=model1_event.model1_candle,
        cisd_candle=cisd_candle,
        closed_candles_after_model1=candles[model1_index + 1:cisd_index + 1],
    )
