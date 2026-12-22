"""Closed-candle CISD confirmation after a detected Model #1 and displacement.

CISD is the first later 15M candle whose body close breaks the Model #1
extreme: above its high for longs, below its low for shorts. Inputs must be
one contiguous closed-candle segment; callers split replay at every gap.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

from model1_detector import Model1Event
from strategy_engine import Candle, Side, cisd_confirmed
from tbs_detector import FIFTEEN_MINUTE_SECONDS


@dataclass(frozen=True)
class CISDEvent:
    """First qualifying CISD close after the displacement candle."""

    side: Side
    model1_index: int
    displacement_index: int
    cisd_index: int
    cisd_time: int
    model1_high: float
    model1_low: float


def _validate_segment(candles: Sequence[Candle]) -> None:
    previous_time: int | None = None
    for candle in candles:
        if isinstance(candle.time, bool) or not isinstance(candle.time, int) or candle.time < 0:
            raise ValueError("15M timestamps must be non-negative integers")
        if candle.time % FIFTEEN_MINUTE_SECONDS:
            raise ValueError("15M timestamp is not interval-aligned")
        try:
            values = tuple(float(value) for value in (
                candle.open, candle.high, candle.low, candle.close
            ))
        except (TypeError, ValueError, OverflowError):
            raise ValueError("15M OHLC values must be numeric") from None
        if not all(math.isfinite(value) for value in values):
            raise ValueError("15M OHLC values must be finite")
        open_, high, low, close = values
        if low > min(open_, close) or high < max(open_, close) or low > high:
            raise ValueError("15M candle has invalid OHLC relationships")
        if previous_time is not None and candle.time != previous_time + FIFTEEN_MINUTE_SECONDS:
            raise ValueError("15M segment contains a data gap; split replay at gaps")
        previous_time = candle.time


def detect_cisd_after_model1(
    candles: Sequence[Candle],
    model1_event: Model1Event,
    segment_validated: bool = False,
) -> CISDEvent | None:
    """Return the first post-displacement closed candle confirming CISD.

    Long CISD: candle close > Model #1 high.
    Short CISD: candle close < Model #1 low.

    The Model #1 and displacement events must refer to candles in this exact
    contiguous segment. The displacement candle itself cannot also confirm
    CISD; only later candles are examined. Returns None when no confirmation
    exists in the supplied closed-candle history.
    """
    if not segment_validated:
        _validate_segment(candles)
    if model1_event.side not in ("long", "short"):
        raise ValueError("Model #1 side must be long or short")
    for name, index in (
        ("Model #1", model1_event.model1_index),
        ("displacement", model1_event.displacement_index),
    ):
        if isinstance(index, bool) or not isinstance(index, int):
            raise ValueError(f"{name} index must be an integer")
        if not 0 <= index < len(candles):
            raise ValueError(f"{name} index is outside the supplied segment")
    if model1_event.model1_index >= model1_event.displacement_index:
        raise ValueError("Model #1 must precede displacement")
    if candles[model1_event.model1_index] != model1_event.model1_candle:
        raise ValueError("Model #1 event does not match the supplied candle segment")
    if candles[model1_event.displacement_index].time != model1_event.displacement_time:
        raise ValueError("displacement event does not match the supplied candle segment")

    model1 = candles[model1_event.model1_index]
    for index in range(model1_event.displacement_index + 1, len(candles)):
        candle = candles[index]
        if cisd_confirmed(candle, model1_event.side, model1.high, model1.low):
            return CISDEvent(
                side=model1_event.side,
                model1_index=model1_event.model1_index,
                displacement_index=model1_event.displacement_index,
                cisd_index=index,
                cisd_time=candle.time,
                model1_high=model1.high,
                model1_low=model1.low,
            )
    return None
