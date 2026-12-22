from __future__ import annotations

import unittest
from unittest.mock import patch

from backtest_replay import GapSafeReplay, ReplayCandle, ReplaySegment
from gap_safe_strategy_replay import run_gap_safe_strategy_replay


def candle(stamp, interval):
    return ReplayCandle(stamp, 100, 101, 99, 100, 1)


def replay(interval, groups, missing=0):
    segments = tuple(
        ReplaySegment(
            index=index,
            candles=tuple(candle(stamp, interval) for stamp in stamps),
        )
        for index, stamps in enumerate(groups)
    )
    return GapSafeReplay(
        interval_seconds=interval,
        segments=segments,
        gaps=(),
        supplied_candles=sum(len(group) for group in groups),
        expected_candles=None,
        missing_candles=missing,
    )


class GapSafeStrategyReplayTests(unittest.TestCase):
    def test_delegates_each_contiguous_segment_without_joining_gaps(self):
        four_hour = replay(14400, [[0, 14400]], missing=1)
        fifteen = replay(900, [[14400, 15300], [18000, 18900]], missing=2)
        expected = (object(),)
        with patch(
            "gap_safe_strategy_replay.build_multi_timeframe_setups",
            return_value=expected,
        ) as build:
            result = run_gap_safe_strategy_replay("XRPUSD", four_hour, fifteen)

        self.assertEqual(build.call_count, 1)
        args = build.call_args.args
        self.assertEqual(args[0], "XRPUSD")
        self.assertEqual([len(x) for x in args[1]], [2])
        self.assertEqual([len(x) for x in args[2]], [2, 2])
        self.assertEqual(result.setups, expected)
        self.assertEqual(result.four_hour_missing_candles, 1)
        self.assertEqual(result.fifteen_minute_missing_candles, 2)
        self.assertEqual(result.four_hour_segment_count, 1)
        self.assertEqual(result.fifteen_minute_segment_count, 2)
        self.assertTrue(result.data_has_gaps)

    def test_reports_gap_free_data(self):
        four_hour = replay(14400, [[0, 14400]])
        fifteen = replay(900, [[14400, 15300]])
        with patch(
            "gap_safe_strategy_replay.build_multi_timeframe_setups",
            return_value=(),
        ):
            result = run_gap_safe_strategy_replay("XRPUSD", four_hour, fifteen)
        self.assertFalse(result.data_has_gaps)
        self.assertEqual(result.setup_count, 0)

    def test_rejects_gold_and_unapproved_symbols(self):
        four_hour = replay(14400, [])
        fifteen = replay(900, [])
        with self.assertRaisesRegex(ValueError, "approved"):
            run_gap_safe_strategy_replay("XAUTUSD", four_hour, fifteen)

    def test_rejects_wrong_timeframe_intervals(self):
        wrong_4h = replay(3600, [])
        fifteen = replay(900, [])
        with self.assertRaisesRegex(ValueError, "4H"):
            run_gap_safe_strategy_replay("XRPUSD", wrong_4h, fifteen)

        four_hour = replay(14400, [])
        wrong_15m = replay(300, [])
        with self.assertRaisesRegex(ValueError, "15M"):
            run_gap_safe_strategy_replay("XRPUSD", four_hour, wrong_15m)


if __name__ == "__main__":
    unittest.main()
