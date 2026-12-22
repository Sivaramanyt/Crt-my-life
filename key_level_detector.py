"""Automatic, closed-candle 4H key-level discovery for CRT context.

Levels become available only when the candle that establishes them has closed.
The caller must pass one contiguous 4H segment; gaps must be split beforehand.
"""
from __future__ import annotations

import math
from typing import Sequence

from crt_context_detector import KeyLevel
from strategy_engine import (
    Candle,
    PriceZone,
    detect_fvg,
    find_model1_order_block,
    is_displacement,
    order_block_zone,
)
from swing_selection import select_confirmed_swing

FOUR_HOUR_SECONDS = 4 * 60 * 60


def _validate_4h_segment(candles: Sequence[Candle]) -> None:
    previous_time: int | None = None
    for candle in candles:
        if isinstance(candle.time, bool) or not isinstance(candle.time, int) or candle.time < 0:
            raise ValueError("4H timestamps must be non-negative integers")
        if candle.time % FOUR_HOUR_SECONDS:
            raise ValueError("4H timestamps must be interval-aligned")
        try:
            values = tuple(float(value) for value in (
                candle.open, candle.high, candle.low, candle.close, candle.volume
            ))
        except (TypeError, ValueError, OverflowError):
            raise ValueError("4H OHLCV values must be numeric") from None
        if not all(math.isfinite(value) for value in values):
            raise ValueError("4H OHLCV values must be finite")
        open_, high, low, close, volume = values
        if low > min(open_, close) or high < max(open_, close) or low > high:
            raise ValueError("4H candle has invalid OHLC relationships")
        if volume < 0:
            raise ValueError("4H volume cannot be negative")
        if previous_time is not None and candle.time != previous_time + FOUR_HOUR_SECONDS:
            raise ValueError("4H candle sequence must be contiguous; split at data gaps")
        previous_time = candle.time


def detect_4h_key_levels(candles: Sequence[Candle]) -> tuple[KeyLevel, ...]:
    """Derive normal FVGs, prior-candle highs/lows, and displacement OBs.

    FVGs become available on their third candle close. Previous high/low
    levels become available at the close of the candle immediately following
    the source candle. An order block becomes available only at the close of
    its confirming displacement candle. No future candle is consulted.
    """
    _validate_4h_segment(candles)
    levels: list[KeyLevel] = []

    for index in range(1, len(candles)):
        previous = candles[index - 1]
        levels.append(KeyLevel(
            kind="previous_high",
            zone=PriceZone(previous.high, previous.high, "previous_high"),
            available_from_index=index,
            label=f"previous_high_from_{index - 1}",
        ))
        levels.append(KeyLevel(
            kind="previous_low",
            zone=PriceZone(previous.low, previous.low, "previous_low"),
            available_from_index=index,
            label=f"previous_low_from_{index - 1}",
        ))

    for third_index in range(2, len(candles)):
        zone = detect_fvg(
            candles[third_index - 2],
            candles[third_index - 1],
            candles[third_index],
        )
        if zone is not None:
            levels.append(KeyLevel(
                kind="fvg",
                zone=zone,
                available_from_index=third_index,
                label=f"{zone.kind}_at_{third_index}",
            ))

    for displacement_index in range(10, len(candles)):
        displacement = candles[displacement_index]
        previous_bodies = [
            candle.body_size
            for candle in candles[displacement_index - 10:displacement_index]
        ]
        for side in ("long", "short"):
            pivot = select_confirmed_swing(candles, displacement_index, side)
            if pivot is None:
                continue
            if not is_displacement(
                displacement, side, previous_bodies, pivot.price
            ):
                continue
            ob_candle = find_model1_order_block(
                candles[:displacement_index], side
            )
            if ob_candle is None:
                continue
            ob_index = next(
                index for index in range(displacement_index - 1, -1, -1)
                if candles[index] is ob_candle
            )
            zone = order_block_zone(ob_candle, side)
            levels.append(KeyLevel(
                kind="order_block",
                zone=zone,
                available_from_index=displacement_index,
                label=f"{side}_order_block_from_{ob_index}_confirmed_{displacement_index}",
            ))
            break

    return tuple(levels)
