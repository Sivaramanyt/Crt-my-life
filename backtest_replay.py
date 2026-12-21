"""Gap-safe, offline historical candle replay primitives.

The replay builder never fills, interpolates, sorts, or edits candles. It
requires caller-supplied candles to be strictly chronological and splits the
series at every missing interval. Strategy lookbacks must be reset at each
segment boundary so no setup can bridge a data gap.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Sequence


@dataclass(frozen=True)
class ReplayCandle:
    """A validated, fully closed OHLCV candle represented by its start time."""

    time: int
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0

    def validate(self, interval_seconds: int) -> None:
        if interval_seconds <= 0:
            raise ValueError("interval_seconds must be positive")
        if isinstance(self.time, bool) or not isinstance(self.time, int) or self.time < 0:
            raise ValueError("candle time must be a non-negative integer")
        if self.time % interval_seconds:
            raise ValueError("candle timestamp is not aligned to its interval")
        values = (self.open, self.high, self.low, self.close, self.volume)
        try:
            numeric = tuple(float(value) for value in values)
        except (TypeError, ValueError, OverflowError):
            raise ValueError("OHLCV values must be numeric") from None
        if not all(math.isfinite(value) for value in numeric):
            raise ValueError("OHLCV values must be finite")
        open_, high, low, close, volume = numeric
        if low > min(open_, close) or high < max(open_, close) or low > high:
            raise ValueError("invalid OHLC relationships")
        if volume < 0:
            raise ValueError("volume cannot be negative")


@dataclass(frozen=True)
class ReplayGap:
    """A missing half-open timestamp range [start, end)."""

    start: int
    end: int
    missing_candles: int


@dataclass(frozen=True)
class ReplaySegment:
    """A contiguous sequence; stateful strategy calculations reset per segment."""

    index: int
    candles: tuple[ReplayCandle, ...]

    @property
    def start_time(self) -> int:
        return self.candles[0].time

    @property
    def end_time(self) -> int:
        return self.candles[-1].time


@dataclass(frozen=True)
class GapSafeReplay:
    interval_seconds: int
    segments: tuple[ReplaySegment, ...]
    gaps: tuple[ReplayGap, ...]
    supplied_candles: int
    expected_candles: int | None
    missing_candles: int

    @property
    def is_contiguous(self) -> bool:
        return self.missing_candles == 0

    @property
    def replayable_candles(self) -> int:
        return sum(len(segment.candles) for segment in self.segments)

    def to_dict(self) -> dict[str, Any]:
        return {
            "interval_seconds": self.interval_seconds,
            "is_contiguous": self.is_contiguous,
            "supplied_candles": self.supplied_candles,
            "replayable_candles": self.replayable_candles,
            "expected_candles": self.expected_candles,
            "missing_candles": self.missing_candles,
            "segments": [
                {
                    "index": segment.index,
                    "start_time": segment.start_time,
                    "end_time": segment.end_time,
                    "candle_count": len(segment.candles),
                }
                for segment in self.segments
            ],
            "gaps": [
                {
                    "start": gap.start,
                    "end": gap.end,
                    "missing_candles": gap.missing_candles,
                }
                for gap in self.gaps
            ],
        }


def replay_candles_from_documents(
    documents: Sequence[dict[str, Any]],
) -> list[ReplayCandle]:
    """Convert Mongo-style documents without silently skipping malformed rows."""
    candles: list[ReplayCandle] = []
    for document in documents:
        try:
            candles.append(
                ReplayCandle(
                    time=int(document["time"]),
                    open=float(document["open"]),
                    high=float(document["high"]),
                    low=float(document["low"]),
                    close=float(document["close"]),
                    volume=float(document.get("volume", 0.0)),
                )
            )
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"invalid candle document: {exc}") from exc
    return candles


def build_gap_safe_replay(
    candles: Sequence[ReplayCandle],
    interval_seconds: int,
    expected_start: int | None = None,
    expected_end: int | None = None,
) -> GapSafeReplay:
    """Split ordered candles at gaps; expected_end is an exclusive boundary.

    No sorting or repair is performed. If expected bounds are supplied, both
    must be interval-aligned and every expected candle timestamp in
    [expected_start, expected_end) is accounted for, including leading and
    trailing missing ranges. Without bounds, only interior gaps are knowable.
    """
    if interval_seconds <= 0:
        raise ValueError("interval_seconds must be positive")
    if (expected_start is None) != (expected_end is None):
        raise ValueError("expected_start and expected_end must be supplied together")
    if expected_start is not None:
        if expected_start < 0 or expected_end is None or expected_end <= expected_start:
            raise ValueError("expected range must be positive and non-negative")
        if expected_start % interval_seconds or expected_end % interval_seconds:
            raise ValueError("expected range boundaries must align to the interval")

    validated: list[ReplayCandle] = []
    previous_time: int | None = None
    for candle in candles:
        candle.validate(interval_seconds)
        if previous_time is not None and candle.time <= previous_time:
            raise ValueError("candles must be strictly chronological with no duplicates")
        if expected_start is not None and expected_end is not None:
            if not expected_start <= candle.time < expected_end:
                raise ValueError("candle timestamp is outside the expected range")
        validated.append(candle)
        previous_time = candle.time

    gaps: list[ReplayGap] = []
    segments: list[ReplaySegment] = []
    current: list[ReplayCandle] = []

    def add_gap(start: int, end: int) -> None:
        count = (end - start) // interval_seconds
        if count > 0:
            gaps.append(ReplayGap(start=start, end=end, missing_candles=count))

    if expected_start is not None and expected_end is not None:
        if not validated:
            add_gap(expected_start, expected_end)
        elif validated[0].time > expected_start:
            add_gap(expected_start, validated[0].time)

    for candle in validated:
        if current and candle.time - current[-1].time > interval_seconds:
            add_gap(current[-1].time + interval_seconds, candle.time)
            segments.append(ReplaySegment(index=len(segments), candles=tuple(current)))
            current = []
        current.append(candle)

    if current:
        segments.append(ReplaySegment(index=len(segments), candles=tuple(current)))

    if expected_start is not None and expected_end is not None and validated:
        trailing_start = validated[-1].time + interval_seconds
        if trailing_start < expected_end:
            add_gap(trailing_start, expected_end)

    expected_count = (
        (expected_end - expected_start) // interval_seconds
        if expected_start is not None and expected_end is not None
        else None
    )
    missing_count = sum(gap.missing_candles for gap in gaps)
    return GapSafeReplay(
        interval_seconds=interval_seconds,
        segments=tuple(segments),
        gaps=tuple(gaps),
        supplied_candles=len(validated),
        expected_candles=expected_count,
        missing_candles=missing_count,
    )
