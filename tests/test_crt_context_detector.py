"""Tests for 4H CRT context detection and mitigation boundaries."""
import unittest

from strategy_engine import Candle, PriceZone
from crt_context_detector import (KeyLevel, detect_crt_contexts, detect_automatic_crt_contexts, FOUR_HOUR_SECONDS)


def c(index, open_, high, low, close):
    return Candle(index * FOUR_HOUR_SECONDS, open_, high, low, close)


class CRTContextDetectorTests(unittest.TestCase):
    def test_thick_crt_and_same_candle_ob_mitigation(self):
        candles = [c(0, 100, 112, 99, 110), c(1, 110, 111, 105, 108)]
        level = KeyLevel("order_block", PriceZone(98, 101, "bullish_order_block"), 0)
        contexts = detect_crt_contexts(candles, [level])
        self.assertEqual(len(contexts), 1)
        self.assertEqual((contexts[0].crt_index, contexts[0].high, contexts[0].low), (0, 112, 99))
        self.assertEqual(contexts[0].midpoint, 105.5)
        self.assertTrue(contexts[0].is_qualified)
        self.assertEqual(contexts[0].mitigations[0].mitigated_at_index, 0)

    def test_immediately_following_4h_candle_qualifies(self):
        candles = [c(0, 100, 112, 99, 110), c(1, 110, 114, 100, 105)]
        level = KeyLevel("fvg", PriceZone(113, 114, "bullish_fvg"), 0)
        context = detect_crt_contexts(candles, [level])[0]
        self.assertTrue(context.is_qualified)
        self.assertEqual(context.mitigations[0].mitigated_at_index, 1)

    def test_third_4h_candle_mitigation_is_too_late(self):
        candles = [
            c(0, 100, 112, 99, 110),
            c(1, 110, 111, 106, 108),
            c(2, 108, 115, 105, 107),
        ]
        level = KeyLevel("order_block", PriceZone(113, 114, "bearish_order_block"), 0)
        context = detect_crt_contexts(candles, [level])[0]
        self.assertFalse(context.is_qualified)

    def test_future_level_is_not_used_for_earlier_crt(self):
        candles = [c(0, 100, 112, 99, 110), c(1, 110, 111, 100, 105)]
        level = KeyLevel("fvg", PriceZone(102, 104, "bullish_fvg"), 1)
        context = detect_crt_contexts(candles, [level])[0]
        self.assertFalse(context.is_qualified)

    def test_previous_high_and_low_use_directional_wick_touch(self):
        candles = [c(0, 100, 112, 99, 110), c(1, 110, 111, 100, 105)]
        levels = [
            KeyLevel("previous_high", PriceZone(112, 112, "previous_high"), 0),
            KeyLevel("previous_low", PriceZone(99, 99, "previous_low"), 0),
        ]
        context = detect_crt_contexts(candles, levels)[0]
        self.assertEqual(len(context.mitigations), 2)

    def test_non_thick_candle_is_not_a_crt(self):
        candles = [c(0, 100, 112, 99, 105)]
        self.assertEqual(detect_crt_contexts(candles, []), ())

    def test_gap_requires_separate_replay_segments(self):
        candles = [c(0, 100, 112, 99, 110), c(2, 110, 111, 100, 105)]
        with self.assertRaisesRegex(ValueError, "contiguous"):
            detect_crt_contexts(candles, [])

    def test_invalid_ohlc_is_rejected(self):
        candles = [Candle(0, 100, 99, 98, 101)]
        with self.assertRaisesRegex(ValueError, "invalid OHLC"):
            detect_crt_contexts(candles, [])

    def test_previous_high_requires_single_price(self):
        candles = [c(0, 100, 112, 99, 110)]
        level = KeyLevel("previous_high", PriceZone(100, 101, "previous_high"), 0)
        with self.assertRaisesRegex(ValueError, "single price"):
            detect_crt_contexts(candles, [level])


    def test_automatic_context_uses_derived_previous_high(self):
        candles = [
            c(0, 100, 105, 95, 99),
            c(1, 100, 111, 99, 110),
        ]
        contexts = detect_automatic_crt_contexts(candles)
        self.assertEqual(len(contexts), 1)
        self.assertEqual(contexts[0].crt_index, 1)
        self.assertTrue(contexts[0].is_qualified)
        self.assertEqual(contexts[0].mitigations[0].level.kind, "previous_high")
        self.assertEqual(contexts[0].mitigations[0].level.zone.low, 105)
        self.assertEqual(contexts[0].mitigations[0].mitigated_at_index, 1)

    def test_automatic_context_rejects_gaps(self):
        candles = [
            c(0, 100, 105, 95, 99),
            c(2, 100, 111, 99, 110),
        ]
        with self.assertRaisesRegex(ValueError, "contiguous"):
            detect_automatic_crt_contexts(candles)


if __name__ == "__main__":
    unittest.main()
