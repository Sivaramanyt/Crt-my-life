"""Closed-candle 15M TBS detection against a qualified 4H CRT context.

The caller supplies one contiguous 15M segment containing only fully closed
candles. A TBS candle must occur after the 4H CRT candle has closed. A
two-sided sweep in one candle is rejected as ambiguous.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

from crt_context_detector import CRTContext
from strategy_engine import Candle, detect_tbs

FIFTEEN_MINUTE_SECONDS = 15 * 60
FOUR_HOUR_SECONDS = 4 * 60 * 60


@dataclass(frozen=True)
class TBSEvent:
    """A confirmed 15M sweep-and-close-back-inside event."""

    side: str
    candle_index: int
    candle_time: int
    crt_time: int
    crt_high: float
    crt_low: float


def _validate_contiguous_15m(candles: Sequence[Candle]) -> None:
    previous_time: int | None = None
    for candle in candles:
        if isinstance(candle.time, bool) or not isinstance(candle.time, int) or candle.time < 0:
            raise ValueError("15M candle timestamps must be non-negative integers")
        if candle.time % FIFTEEN_MINUTE_SECONDS:
            raise ValueError("15M candle timestamp is not interval-aligned")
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
            raise ValueError("15M candle sequence must be contiguous; split at data gaps")
        previous_time = candle.time


def detect_tbs_events(
    candles: Sequence[Candle],
    crt_context: CRTContext,
) -> tuple[TBSEvent, ...]:
    """Detect long/short TBS events after a qualified 4H CRT has closed.

    Long: trade below CRT low, then close above CRT low.
    Short: trade above CRT high, then close below CRT high.
    The input is a closed-candle-only contract; this function never reads an
    unfinished candle or fills missing timestamps.
    """
    if not crt_context.is_qualified:
        raise ValueError("TBS detection requires a qualified CRT context")
    if not all(math.isfinite(float(value)) for value in (
        crt_context.high, crt_context.low
    )) or crt_context.high <= crt_context.low:
        raise ValueError("CRT context has invalid high/low")
    if isinstance(crt_context.crt_time, bool) or not isinstance(crt_context.crt_time, int):
        raise ValueError("CRT context timestamp must be an integer")

    _validate_contiguous_15m(candles)
    crt_close_time = crt_context.crt_time + FOUR_HOUR_SECONDS
    events: list[TBSEvent] = []

    for index, candle in enumerate(candles):
        # 15M candle timestamps are opening times; only candles beginning
        # at/after the 4H close can use the completed CRT context.
        if candle.time < crt_close_time:
            continue
        long_tbs = detect_tbs(candle, "long", crt_context.high, crt_context.low)
        short_tbs = detect_tbs(candle, "short", crt_context.high, crt_context.low)
        if long_tbs and short_tbs:
            continue
        if long_tbs:
            events.append(TBSEvent(
                "long", index, candle.time, crt_context.crt_time,
                crt_context.high, crt_context.low
            ))
        elif short_tbs:
            events.append(TBSEvent(
                "short", index, candle.time, crt_context.crt_time,
                crt_context.high, crt_context.low
            ))

    return tuple(events)
