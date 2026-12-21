"""Tests for isolated strategy state across replay segment boundaries."""
import unittest

from backtest_replay import ReplayCandle, build_gap_safe_replay
from backtest_state_replay import run_segment_scoped_replay


INTERVAL = 900


def candle(stamp):
    return ReplayCandle(stamp, 10.0, 12.0, 9.0, 11.0, 1.0)


class SegmentScopedReplayTests(unittest.TestCase):
    def test_state_is_fresh_for_each_segment_and_never_crosses_gap(self):
        replay = build_gap_safe_replay(
            [candle(0), candle(900), candle(2700), candle(3600)], INTERVAL
        )
        created_states = []
        seen = []

        def make_state(segment):
            state = {"segment": segment.index, "count": 0}
            created_states.append(state)
            return state

        def process(item, state):
            state["count"] += 1
            seen.append((item.time, state["segment"], state["count"]))
            return (item.time, state["segment"])

        result = run_segment_scoped_replay(replay, make_state, process)

        self.assertEqual(len(created_states), 2)
        self.assertIsNot(created_states[0], created_states[1])
        self.assertEqual([entry[2] for entry in seen], [1, 2, 1, 2])
        self.assertEqual(result.candles_processed, 4)
        self.assertEqual(result.event_count, 4)
        self.assertEqual(
            [segment.events for segment in result.segments],
            [((0, 0), (900, 0)), ((2700, 1), (3600, 1))],
        )
        self.assertEqual(result.missing_candles, 1)

    def test_empty_replay_does_not_create_state(self):
        replay = build_gap_safe_replay([], INTERVAL)
        calls = []
        result = run_segment_scoped_replay(
            replay,
            lambda segment: calls.append(segment) or {},
            lambda item, state: None,
        )
        self.assertEqual(calls, [])
        self.assertEqual(result.candles_processed, 0)
        self.assertEqual(result.event_count, 0)

    def test_callback_receives_closed_candles_in_chronological_order(self):
        replay = build_gap_safe_replay(
            [candle(0), candle(900), candle(1800)], INTERVAL
        )
        seen = []
        run_segment_scoped_replay(
            replay, lambda segment: [], lambda item, state: seen.append(item.time)
        )
        self.assertEqual(seen, [0, 900, 1800])

    def test_malformed_segment_is_rejected_before_processing(self):
        replay = build_gap_safe_replay([candle(0), candle(900)], INTERVAL)
        malformed = type(replay)(
            interval_seconds=INTERVAL,
            segments=(type(replay.segments[0])(index=0, candles=(candle(0), candle(1800))),),
            gaps=(),
            supplied_candles=2,
            expected_candles=None,
            missing_candles=0,
        )
        processed = []
        with self.assertRaisesRegex(ValueError, "contiguous"):
            run_segment_scoped_replay(
                malformed, lambda segment: {}, lambda item, state: processed.append(item.time)
            )
        self.assertEqual(processed, [])

    def test_adjacent_segments_are_rejected_as_noncanonical(self):
        replay = build_gap_safe_replay([candle(0), candle(900)], INTERVAL)
        malformed = type(replay)(
            interval_seconds=INTERVAL,
            segments=(
                type(replay.segments[0])(index=0, candles=(candle(0),)),
                type(replay.segments[0])(index=1, candles=(candle(900),)),
            ),
            gaps=(),
            supplied_candles=2,
            expected_candles=None,
            missing_candles=0,
        )
        with self.assertRaisesRegex(ValueError, "must be merged"):
            run_segment_scoped_replay(malformed, lambda segment: {}, lambda item, state: None)


if __name__ == "__main__":
    unittest.main()
