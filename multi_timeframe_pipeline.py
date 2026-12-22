"""Automatic gap-safe bridge from 4H CRT context to 15M setup candidates.

Each supplied candle sequence must already be split into contiguous segments.
A 15M segment is considered only after the 4H CRT candle has fully closed.
No setup state or 15M lookback is carried across segment boundaries.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from crt_context_detector import CRTContext, detect_automatic_crt_contexts, FOUR_HOUR_SECONDS
from strategy_engine import Candle, SYMBOLS
from strategy_pipeline import DisplacementCandidate, PipelineSetup, build_setup_candidates

FIFTEEN_MINUTES_SECONDS = 15 * 60


@dataclass(frozen=True)
class MultiTimeframeSetup:
    """A setup linked to the exact 4H and 15M replay segments that produced it."""

    symbol: str
    four_hour_segment_index: int
    fifteen_minute_segment_index: int
    crt_context: CRTContext
    setup: PipelineSetup


def _validate_segment(candles: Sequence[Candle], interval: int, label: str) -> None:
    previous_time: int | None = None
    for candle in candles:
        if isinstance(candle.time, bool) or not isinstance(candle.time, int) or candle.time < 0:
            raise ValueError(f"{label} timestamps must be non-negative integers")
        if candle.time % interval:
            raise ValueError(f"{label} timestamps must be interval-aligned")
        if previous_time is not None and candle.time != previous_time + interval:
            raise ValueError(f"{label} segment must be contiguous; split at data gaps")
        previous_time = candle.time


def build_multi_timeframe_setups(
    symbol: str,
    four_hour_segments: Sequence[Sequence[Candle]],
    fifteen_minute_segments: Sequence[Sequence[Candle]],
) -> tuple[MultiTimeframeSetup, ...]:
    """Discover qualified 4H CRT contexts and scan eligible 15M segments.

    The 4H context is derived independently inside each contiguous 4H segment.
    A 15M segment is sliced at the first candle whose start time is at or after
    the CRT candle close. The slice remains within its original gap-bounded
    segment. Every later closed 15M candle is considered as a displacement
    candidate; the existing deterministic pipeline rejects invalid candidates
    and emits at most one setup per TBS. This function is offline only.
    """
    if symbol not in SYMBOLS:
        raise ValueError("symbol is not an approved trading candidate")

    for segment in four_hour_segments:
        _validate_segment(segment, FOUR_HOUR_SECONDS, "4H")
    for segment in fifteen_minute_segments:
        _validate_segment(segment, FIFTEEN_MINUTES_SECONDS, "15M")

    results: list[MultiTimeframeSetup] = []
    for four_hour_index, four_hour_segment in enumerate(four_hour_segments):
        contexts = detect_automatic_crt_contexts(four_hour_segment)
        for context in contexts:
            if not context.is_qualified:
                continue
            crt_close_time = context.crt_time + FOUR_HOUR_SECONDS
            for fifteen_minute_index, source_segment in enumerate(fifteen_minute_segments):
                start_index = next(
                    (i for i, candle in enumerate(source_segment)
                     if candle.time >= crt_close_time),
                    None,
                )
                if start_index is None:
                    continue
                eligible_candles = tuple(source_segment[start_index:])
                if not eligible_candles:
                    continue
                candidates = tuple(
                    DisplacementCandidate(candle_index=i)
                    for i in range(len(eligible_candles))
                )
                setups = build_setup_candidates(
                    symbol, context, eligible_candles, candidates
                )
                results.extend(
                    MultiTimeframeSetup(
                        symbol=symbol,
                        four_hour_segment_index=four_hour_index,
                        fifteen_minute_segment_index=fifteen_minute_index,
                        crt_context=context,
                        setup=setup,
                    )
                    for setup in setups
                )
    return tuple(results)
