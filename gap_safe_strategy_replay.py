"""Gap-safe coordinator for automatic multi-timeframe offline strategy replay.

This layer accepts already validated Replay objects, converts each contiguous
segment without joining across gaps, and delegates setup detection to the
automatic 4H-to-15M pipeline. It does not simulate fills or calculate P&L.
"""
from __future__ import annotations

from dataclasses import dataclass

from backtest_replay import GapSafeReplay, ReplayCandle
from multi_timeframe_pipeline import MultiTimeframeSetup, build_multi_timeframe_setups
from strategy_engine import Candle, SYMBOLS
from crt_context_detector import FOUR_HOUR_SECONDS
from multi_timeframe_pipeline import FIFTEEN_MINUTES_SECONDS


@dataclass(frozen=True)
class GapSafeStrategyReplayResult:
    """Setup results plus the original data-quality report for both timeframes."""

    symbol: str
    four_hour_missing_candles: int
    fifteen_minute_missing_candles: int
    four_hour_segment_count: int
    fifteen_minute_segment_count: int
    setups: tuple[MultiTimeframeSetup, ...]

    @property
    def setup_count(self) -> int:
        return len(self.setups)

    @property
    def data_has_gaps(self) -> bool:
        return bool(self.four_hour_missing_candles or self.fifteen_minute_missing_candles)


def _to_strategy_candle(candle: ReplayCandle) -> Candle:
    """Preserve validated values and timestamp exactly; no normalization."""
    return Candle(
        time=candle.time,
        open=candle.open,
        high=candle.high,
        low=candle.low,
        close=candle.close,
        volume=candle.volume,
    )


def _segments_to_strategy_candles(replay: GapSafeReplay) -> tuple[tuple[Candle, ...], ...]:
    return tuple(
        tuple(_to_strategy_candle(candle) for candle in segment.candles)
        for segment in replay.segments
    )


def run_gap_safe_strategy_replay(
    symbol: str,
    four_hour_replay: GapSafeReplay,
    fifteen_minute_replay: GapSafeReplay,
) -> GapSafeStrategyReplayResult:
    """Run setup discovery while preserving each timeframe's gap boundaries.

    The replay inputs must have been built by build_gap_safe_replay. A gap
    produces separate segments; each segment is processed independently by
    the setup pipeline. The function intentionally allows partial history for
    research diagnostics, but its result always exposes missing-candle counts
    and must not be described as a complete 12-month backtest.
    """
    if symbol not in SYMBOLS:
        raise ValueError("symbol is not an approved trading candidate")
    if four_hour_replay.interval_seconds != FOUR_HOUR_SECONDS:
        raise ValueError("4H replay must use 14400-second candles")
    if fifteen_minute_replay.interval_seconds != FIFTEEN_MINUTES_SECONDS:
        raise ValueError("15M replay must use 900-second candles")

    four_hour_segments = _segments_to_strategy_candles(four_hour_replay)
    fifteen_minute_segments = _segments_to_strategy_candles(fifteen_minute_replay)

    setups = build_multi_timeframe_setups(
        symbol,
        four_hour_segments,
        fifteen_minute_segments,
    )

    return GapSafeStrategyReplayResult(
        symbol=symbol,
        four_hour_missing_candles=four_hour_replay.missing_candles,
        fifteen_minute_missing_candles=fifteen_minute_replay.missing_candles,
        four_hour_segment_count=len(four_hour_replay.segments),
        fifteen_minute_segment_count=len(fifteen_minute_replay.segments),
        setups=setups,
    )
