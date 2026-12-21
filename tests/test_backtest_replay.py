"""Unit tests for gap-safe historical replay segmentation."""
import unittest

from backtest_replay import (
    ReplayCandle,
    build_gap_safe_replay,
    replay_candles_from_documents,
)

INTERVAL = 900


def candle(stamp):
    return ReplayCandle(stamp, 10.0, 12.0, 9.0, 11.0, 100.0)


class GapSafeReplayTests(unittest.TestCase):
    def test_contiguous_series_is_one_segment(self):
        replay = build_gap_safe_replay(
            [candle(0), candle(900), candle(1800)], INTERVAL, 0, 2700
        )
        self.assertTrue(replay.is_contiguous)
        self.assertEqual(replay.missing_candles, 0)
        self.assertEqual(len(replay.segments), 1)
        self.assertEqual(len(replay.segments[0].candles), 3)

    def test_internal_gap_splits_segments_and_is_not_filled(self):
        replay = build_gap_safe_replay(
            [candle(0), candle(900), candle(2700), candle(3600)], INTERVAL, 0, 4500
        )
        self.assertFalse(replay.is_contiguous)
        self.assertEqual(replay.missing_candles, 1)
        self.assertEqual([len(s.candles) for s in replay.segments], [2, 2])
        self.assertEqual(replay.gaps[0].start, 1800)
        self.assertEqual(replay.gaps[0].end, 2700)

    def test_leading_and_trailing_gaps_are_reported(self):
        replay = build_gap_safe_replay(
            [candle(900), candle(1800)], INTERVAL, 0, 3600
        )
        self.assertEqual(replay.missing_candles, 2)
        self.assertEqual(
            [(gap.start, gap.end) for gap in replay.gaps],
            [(0, 900), (2700, 3600)],
        )

    def test_empty_series_with_bounds_is_fully_missing(self):
        replay = build_gap_safe_replay([], INTERVAL, 0, 2700)
        self.assertEqual(replay.missing_candles, 3)
        self.assertEqual(replay.segments, ())

    def test_unbounded_series_reports_internal_gap_only(self):
        replay = build_gap_safe_replay([candle(0), candle(1800)], INTERVAL)
        self.assertEqual(replay.missing_candles, 1)
        self.assertEqual(len(replay.segments), 2)

    def test_out_of_order_candles_are_rejected_not_sorted(self):
        with self.assertRaisesRegex(ValueError, "strictly chronological"):
            build_gap_safe_replay([candle(900), candle(0)], INTERVAL)

    def test_duplicate_timestamps_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "strictly chronological"):
            build_gap_safe_replay([candle(0), candle(0)], INTERVAL)

    def test_misaligned_timestamp_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "not aligned"):
            build_gap_safe_replay([candle(1)], INTERVAL)

    def test_invalid_ohlc_is_rejected(self):
        invalid = ReplayCandle(0, 10.0, 10.5, 11.0, 10.2, 1.0)
        with self.assertRaisesRegex(ValueError, "invalid OHLC"):
            build_gap_safe_replay([invalid], INTERVAL)

    def test_outside_expected_window_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "outside the expected range"):
            build_gap_safe_replay([candle(2700)], INTERVAL, 0, 2700)

    def test_unpaired_or_unaligned_bounds_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "supplied together"):
            build_gap_safe_replay([], INTERVAL, 0, None)
        with self.assertRaisesRegex(ValueError, "boundaries must align"):
            build_gap_safe_replay([], INTERVAL, 1, 1801)

    def test_document_conversion_does_not_skip_bad_rows(self):
        docs = [{
            "time": 0, "open": 10, "high": 12, "low": 9,
            "close": 11, "volume": 100,
        }]
        self.assertEqual(replay_candles_from_documents(docs), [candle(0)])
        with self.assertRaisesRegex(ValueError, "invalid candle document"):
            replay_candles_from_documents([{"time": 0}])


if __name__ == "__main__":
    unittest.main()
