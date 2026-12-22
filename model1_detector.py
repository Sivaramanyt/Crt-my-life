"""Closed-candle Model #1 identification after a confirmed TBS.

A caller supplies a confirmed swing level and a candidate displacement index.
This keeps pivot-selection policy explicit and avoids lookahead: the detector
only accepts the supplied swing level as an already-confirmed fact.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

from strategy_engine import (
    Candle,
    Side,
    is_displacement,
    is_valid_model1_spacing,
    MODEL1_MIN_GAP,
    MODEL1_MAX_GAP,
)
from tbs_detector import TBSEvent, FIFTEEN_MINUTE_SECONDS


@dataclass(frozen=True)
class Model1Event:
    side: Side
    tbs_index: int
    model1_index: int
    displacement_index: int
    candles_between_tbs_and_model1: int
    model1_candle: Candle
    displacement_time: int
    confirmed_swing_level: float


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


def detect_model1_for_displacement(
    candles: Sequence[Candle],
    tbs_event: TBSEvent,
    displacement_index: int,
    confirmed_swing_level: float,
    segment_validated: bool = False,
) -> Model1Event | None:
    """Return the last opposite-colour candle before a valid displacement.

    There must be 2–6 complete candles strictly between TBS and Model #1.
    The Model #1 candle must occur after TBS and before displacement. The
    displacement body must be >=1.5x the average of the ten immediately
    preceding bodies and close beyond the caller-supplied confirmed swing.
    Returns None for a non-displacement or invalid Model #1 spacing.
    """
    if not segment_validated:
        _validate_segment(candles)
    if not isinstance(tbs_event.side, str) or tbs_event.side not in ("long", "short"):
        raise ValueError("TBS side must be long or short")
    if isinstance(tbs_event.candle_index, bool) or not isinstance(tbs_event.candle_index, int):
        raise ValueError("TBS candle index must be an integer")
    if not 0 <= tbs_event.candle_index < len(candles):
        raise ValueError("TBS candle index is outside the segment")
    if candles[tbs_event.candle_index].time != tbs_event.candle_time:
        raise ValueError("TBS event does not match the supplied candle segment")
    if isinstance(displacement_index, bool) or not isinstance(displacement_index, int):
        raise ValueError("displacement index must be an integer")
    if not tbs_event.candle_index < displacement_index < len(candles):
        raise ValueError("displacement must occur after TBS inside the segment")
    try:
        swing = float(confirmed_swing_level)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("confirmed swing level must be numeric") from None
    if not math.isfinite(swing):
        raise ValueError("confirmed swing level must be finite")

    displacement = candles[displacement_index]
    prior = candles[max(0, displacement_index - 10):displacement_index]
    if len(prior) < 10:
        return None
    body_sizes = [candle.body_size for candle in prior]
    if not is_displacement(displacement, tbs_event.side, body_sizes, swing):
        return None

    # Search backward so the selected candle is the final opposite-colour
    # candle before the displacement leg.
    for model1_index in range(displacement_index - 1, tbs_event.candle_index, -1):
        model1 = candles[model1_index]
        opposite_colour = (
            model1.is_bearish if tbs_event.side == "long" else model1.is_bullish
        )
        if not opposite_colour:
            continue
        between = model1_index - tbs_event.candle_index - 1
        if not is_valid_model1_spacing(between):
            return None
        return Model1Event(
            side=tbs_event.side,
            tbs_index=tbs_event.candle_index,
            model1_index=model1_index,
            displacement_index=displacement_index,
            candles_between_tbs_and_model1=between,
            model1_candle=model1,
            displacement_time=displacement.time,
            confirmed_swing_level=swing,
        )
    return None
