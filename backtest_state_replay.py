"""Segment-scoped state runner for gap-safe offline historical replay.

Each contiguous replay segment receives a newly-created strategy state object.
No state is carried across missing-candle boundaries. This module deliberately
does not detect CRT/TBS signals or simulate trades; it provides the safe
orchestration boundary for those later components.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Generic, TypeVar

from backtest_replay import GapSafeReplay, ReplayCandle, ReplaySegment

StateT = TypeVar("StateT")
EventT = TypeVar("EventT")


@dataclass(frozen=True)
class SegmentReplayResult(Generic[EventT]):
    """Summary of processing one contiguous segment with isolated state."""

    segment_index: int
    start_time: int
    end_time: int
    candles_processed: int
    events: tuple[EventT, ...]


@dataclass(frozen=True)
class StatefulReplayResult(Generic[EventT]):
    """Replay summary retaining the original gap report and per-segment events."""

    interval_seconds: int
    supplied_candles: int
    missing_candles: int
    segments: tuple[SegmentReplayResult[EventT], ...]

    @property
    def candles_processed(self) -> int:
        return sum(segment.candles_processed for segment in self.segments)

    @property
    def event_count(self) -> int:
        return sum(len(segment.events) for segment in self.segments)


StateFactory = Callable[[ReplaySegment], StateT]
CandleProcessor = Callable[[ReplayCandle, StateT], EventT | None]


def run_segment_scoped_replay(
    replay: GapSafeReplay,
    state_factory: StateFactory[StateT],
    process_candle: CandleProcessor[StateT, EventT],
) -> StatefulReplayResult[EventT]:
    """Process candles chronologically, creating fresh state for every segment.

    The factory is invoked exactly once per segment. A processor can emit an
    event by returning a non-None value. Events are grouped by segment so
    downstream code can never mistake a gap-separated sequence for continuity.

    The function validates segment shape before invoking strategy callbacks.
    It does not sort, fill, interpolate, or mutate source candles.
    """
    if replay.interval_seconds <= 0:
        raise ValueError("replay interval_seconds must be positive")

    segment_results: list[SegmentReplayResult[EventT]] = []
    previous_segment_end: int | None = None
    total_candles = 0

    for expected_index, segment in enumerate(replay.segments):
        if segment.index != expected_index:
            raise ValueError("replay segment indices must be consecutive from zero")
        if not segment.candles:
            raise ValueError("replay segments cannot be empty")

        previous_time: int | None = None
        for candle in segment.candles:
            candle.validate(replay.interval_seconds)
            if previous_time is not None and candle.time != previous_time + replay.interval_seconds:
                raise ValueError("each replay segment must contain contiguous candles")
            if previous_time is None and previous_segment_end is not None:
                if candle.time <= previous_segment_end:
                    raise ValueError("replay segments must be chronologically separated")
                if candle.time == previous_segment_end + replay.interval_seconds:
                    raise ValueError("adjacent replay segments must be merged")
            previous_time = candle.time

        state = state_factory(segment)
        events: list[EventT] = []
        for candle in segment.candles:
            event = process_candle(candle, state)
            if event is not None:
                events.append(event)

        segment_results.append(
            SegmentReplayResult(
                segment_index=segment.index,
                start_time=segment.start_time,
                end_time=segment.end_time,
                candles_processed=len(segment.candles),
                events=tuple(events),
            )
        )
        total_candles += len(segment.candles)
        previous_segment_end = segment.end_time

    if total_candles != replay.replayable_candles:
        raise ValueError("replay candle count is inconsistent")

    return StatefulReplayResult(
        interval_seconds=replay.interval_seconds,
        supplied_candles=replay.supplied_candles,
        missing_candles=replay.missing_candles,
        segments=tuple(segment_results),
    )
