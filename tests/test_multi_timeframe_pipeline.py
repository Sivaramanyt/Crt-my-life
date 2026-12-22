from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from strategy_engine import Candle
import multi_timeframe_pipeline as pipeline


class MultiTimeframePipelineTests(unittest.TestCase):
    def _candles(self, start, count, interval):
        return [
            Candle(start + i * interval, 100, 101, 99, 100)
            for i in range(count)
        ]

    def test_only_scans_15m_candles_after_crt_close(self):
        four_hour = self._candles(0, 2, 14400)
        fifteen_minute = self._candles(0, 20, 900)
        context = SimpleNamespace(crt_time=0, is_qualified=True)
        captured = []

        def fake_build(symbol, ctx, candles, candidates):
            captured.append((symbol, ctx, candles, candidates))
            return ()

        with (
            patch.object(pipeline, "detect_automatic_crt_contexts", return_value=(context,)),
            patch.object(pipeline, "build_setup_candidates", side_effect=fake_build),
        ):
            result = pipeline.build_multi_timeframe_setups(
                "XRPUSD", [four_hour], [fifteen_minute]
            )

        self.assertEqual(result, ())
        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0][2][0].time, 14400)
        self.assertEqual(len(captured[0][2]), 4)
        self.assertEqual(
            [item.candle_index for item in captured[0][3]],
            [0, 1, 2, 3],
        )

    def test_does_not_use_15m_segment_ending_before_crt_close(self):
        four_hour = self._candles(0, 2, 14400)
        fifteen_minute = self._candles(0, 16, 900)
        context = SimpleNamespace(crt_time=0, is_qualified=True)
        with (
            patch.object(pipeline, "detect_automatic_crt_contexts", return_value=(context,)),
            patch.object(pipeline, "build_setup_candidates") as build,
        ):
            result = pipeline.build_multi_timeframe_setups(
                "XRPUSD", [four_hour], [fifteen_minute]
            )
        self.assertEqual(result, ())
        build.assert_not_called()

    def test_unqualified_crt_context_is_skipped(self):
        four_hour = self._candles(0, 2, 14400)
        fifteen_minute = self._candles(0, 20, 900)
        context = SimpleNamespace(crt_time=0, is_qualified=False)
        with (
            patch.object(pipeline, "detect_automatic_crt_contexts", return_value=(context,)),
            patch.object(pipeline, "build_setup_candidates") as build,
        ):
            result = pipeline.build_multi_timeframe_setups(
                "XRPUSD", [four_hour], [fifteen_minute]
            )
        self.assertEqual(result, ())
        build.assert_not_called()

    def test_rejects_unapproved_symbol_including_gold(self):
        with self.assertRaisesRegex(ValueError, "approved"):
            pipeline.build_multi_timeframe_setups("XAUTUSD", [], [])

    def test_rejects_gapped_15m_segment(self):
        four_hour = self._candles(0, 2, 14400)
        fifteen_minute = self._candles(0, 3, 900) + self._candles(3600, 2, 900)
        with self.assertRaisesRegex(ValueError, "contiguous"):
            pipeline.build_multi_timeframe_setups(
                "XRPUSD", [four_hour], [fifteen_minute]
            )

    def test_rejects_gapped_4h_segment(self):
        four_hour = [self._candles(0, 1, 14400)[0],
                     self._candles(28800, 1, 14400)[0]]
        with self.assertRaisesRegex(ValueError, "contiguous"):
            pipeline.build_multi_timeframe_setups("XRPUSD", [four_hour], [])

    def test_each_15m_gap_segment_is_processed_independently(self):
        four_hour = self._candles(0, 2, 14400)
        first = self._candles(14400, 2, 900)
        second = self._candles(21600, 2, 900)
        context = SimpleNamespace(crt_time=0, is_qualified=True)
        with (
            patch.object(pipeline, "detect_automatic_crt_contexts", return_value=(context,)),
            patch.object(pipeline, "build_setup_candidates", return_value=()) as build,
        ):
            pipeline.build_multi_timeframe_setups(
                "XRPUSD", [four_hour], [first, second]
            )
        self.assertEqual(build.call_count, 2)
        self.assertEqual(build.call_args_list[0].args[2][0].time, 14400)
        self.assertEqual(build.call_args_list[1].args[2][0].time, 21600)


if __name__ == "__main__":
    unittest.main()
