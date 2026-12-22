"""Closed-candle 4H CRT context detection with bounded key-level mitigation.

This module identifies thick CRT candles and checks supplied, already-known
key levels for mitigation during the CRT candle or its immediate successor.
It deliberately does not infer key levels, scan 15M TBS/CISD, or create trades.
Callers must pass levels with the index at which each level became knowable.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal, Sequence

from strategy_engine import Candle, PriceZone, is_thick_crt_candle

FOUR_HOUR_SECONDS = 4 * 60 * 60
KeyLevelKind = Literal["order_block", "fvg", "previous_high", "previous_low"]


@dataclass(frozen=True)
class KeyLevel:
    """A price zone/level and the first candle index when it was knowable."""

    kind: KeyLevelKind
    zone: PriceZone
    available_from_index: int
    label: str = ""

    def validate(self, candle_count: int) -> None:
        if self.kind not in ("order_block", "fvg", "previous_high", "previous_low"):
            raise ValueError("unsupported key-level kind")
        if isinstance(self.available_from_index, bool) or not isinstance(self.available_from_index, int):
            raise ValueError("available_from_index must be an integer")
        if not 0 <= self.available_from_index < candle_count:
            raise ValueError("key-level availability index is outside the candle series")
        if not all(math.isfinite(float(value)) for value in (self.zone.low, self.zone.high)):
            raise ValueError("key-level prices must be finite")
        if self.zone.low > self.zone.high:
            raise ValueError("key-level zone is invalid")
        if self.kind in ("previous_high", "previous_low") and self.zone.low != self.zone.high:
            raise ValueError("previous high/low must be represented as a single price")


@dataclass(frozen=True)
class LevelMitigation:
    level: KeyLevel
    mitigated_at_index: int
    mitigated_at_time: int


@dataclass(frozen=True)
class CRTContext:
    crt_index: int
    crt_time: int
    high: float
    low: float
    midpoint: float
    mitigations: tuple[LevelMitigation, ...]

    @property
    def is_qualified(self) -> bool:
        return bool(self.mitigations)


def _validate_contiguous_4h(candles: Sequence[Candle]) -> None:
    previous_time: int | None = None
    for candle in candles:
        if isinstance(candle.time, bool) or not isinstance(candle.time, int) or candle.time < 0:
            raise ValueError("4H candle timestamps must be non-negative integers")
        if candle.time % FOUR_HOUR_SECONDS:
            raise ValueError("4H candle timestamp is not interval-aligned")
        values = (candle.open, candle.high, candle.low, candle.close)
        try:
            numbers = tuple(float(value) for value in values)
        except (TypeError, ValueError, OverflowError):
            raise ValueError("4H OHLC values must be numeric") from None
        if not all(math.isfinite(value) for value in numbers):
            raise ValueError("4H OHLC values must be finite")
        open_, high, low, close = numbers
        if low > min(open_, close) or high < max(open_, close) or low > high:
            raise ValueError("4H candle has invalid OHLC relationships")
        if previous_time is not None and candle.time != previous_time + FOUR_HOUR_SECONDS:
            raise ValueError("4H candle sequence must be contiguous; split at data gaps")
        previous_time = candle.time


def _level_touched(level: KeyLevel, candle: Candle) -> bool:
    price = level.zone.low
    if level.kind == "previous_high":
        return candle.high >= price
    if level.kind == "previous_low":
        return candle.low <= price
    return candle.high >= level.zone.low and candle.low <= level.zone.high


def detect_crt_contexts(
    candles: Sequence[Candle],
    key_levels: Sequence[KeyLevel],
) -> tuple[CRTContext, ...]:
    """Return thick CRT candles and levels mitigated in the allowed 0/1 window.

    The input must be one contiguous 4H replay segment. Each key level carries
    its availability index, preventing levels discovered in the future from
    being used by an earlier CRT. Missing following candles are not invented.
    """
    _validate_contiguous_4h(candles)
    for level in key_levels:
        level.validate(len(candles))

    contexts: list[CRTContext] = []
    for crt_index, crt_candle in enumerate(candles):
        if not is_thick_crt_candle(crt_candle):
            continue

        mitigations: list[LevelMitigation] = []
        for level in key_levels:
            if level.available_from_index > crt_index:
                continue
            for mitigation_index in (crt_index, crt_index + 1):
                if mitigation_index >= len(candles):
                    continue
                mitigation_candle = candles[mitigation_index]
                if _level_touched(level, mitigation_candle):
                    mitigations.append(
                        LevelMitigation(
                            level=level,
                            mitigated_at_index=mitigation_index,
                            mitigated_at_time=mitigation_candle.time,
                        )
                    )
                    break

        contexts.append(
            CRTContext(
                crt_index=crt_index,
                crt_time=crt_candle.time,
                high=crt_candle.high,
                low=crt_candle.low,
                midpoint=(crt_candle.high + crt_candle.low) / 2.0,
                mitigations=tuple(mitigations),
            )
        )
    return tuple(contexts)


def detect_automatic_crt_contexts(
    candles: Sequence[Candle],
) -> tuple[CRTContext, ...]:
    """Detect CRT contexts using key levels derived from the same 4H segment.

    Key levels are generated with their closed-candle availability indices,
    then passed through the existing bounded mitigation detector. The local
    import avoids a module cycle because key_level_detector uses KeyLevel.
    """
    from key_level_detector import detect_4h_key_levels

    key_levels = detect_4h_key_levels(candles)
    return detect_crt_contexts(candles, key_levels)
