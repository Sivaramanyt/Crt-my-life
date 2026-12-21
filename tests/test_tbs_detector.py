"""Tests for closed-candle 15M TBS detection."""
import unittest

from crt_context_detector import CRTContext, LevelMitigation, KeyLevel
from strategy_engine import Candle, PriceZone
from tbs_detector import detect_tbs_events, FIFTEEN_MINUTE_SECONDS, FOUR_HOUR_SECONDS


def c(index, open_, high, low, close):
    return Candle(index * FIFTEEN_MINUTE_SECONDS, open_, high, low, close)


def qualified_crt():
    level = KeyLevel("previous_low", PriceZone(90, 90, "previous_low"), 0)
    mitigation = LevelMitigation(level, 0, 0)
    return CRTContext(0, 0, 110, 90, 100, (mitigation,))


class TBSDetectorTests(unittest.TestCase):
    def test_long_tbs_requires_sweep_and_close_back_above_low(self):
        candles = [
            c(16, 100, 105, 89, 95),
            c(17, 95, 104, 91, 99),
        ]
        events = detect_tbs_events(candles, qualified_crt())
        self.assertEqual(len(events), 1)
        self.assertEqual((events[0].side, events[0].candle_index), ("long", 0))

    def test_short_tbs_requires_sweep_and_close_back_below_high(self):
        candles = [c(16, 100, 111, 95, 105)]
        events = detect_tbs_events(candles, qualified_crt())
        self.assertEqual([event.side for event in events], ["short"])

    def test_wick_sweep_without_close_back_inside_is_rejected(self):
        candles = [
            c(16, 100, 105, 89, 89.5),
            c(17, 100, 111, 95, 110.5),
        ]
        self.assertEqual(detect_tbs_events(candles, qualified_crt()), ())

    def test_candles_before_crt_close_are_ignored(self):
        candles = [c(15, 100, 105, 89, 95), c(16, 100, 105, 89, 95)]
        events = detect_tbs_events(candles, qualified_crt())
        self.assertEqual([event.candle_index for event in events], [1])

    def test_unqualified_crt_is_rejected(self):
        context = CRTContext(0, 0, 110, 90, 100, ())
        with self.assertRaisesRegex(ValueError, "qualified"):
            detect_tbs_events([c(16, 100, 105, 89, 95)], context)

    def test_gap_requires_separate_replay_segments(self):
        candles = [c(16, 100, 105, 89, 95), c(18, 100, 105, 89, 95)]
        with self.assertRaisesRegex(ValueError, "contiguous"):
            detect_tbs_events(candles, qualified_crt())

    def test_two_sided_sweep_is_rejected_as_ambiguous(self):
        candles = [c(16, 100, 112, 88, 100)]
        self.assertEqual(detect_tbs_events(candles, qualified_crt()), ())

    def test_invalid_ohlc_is_rejected(self):
        candles = [Candle(16 * FIFTEEN_MINUTE_SECONDS, 100, 99, 98, 101)]
        with self.assertRaisesRegex(ValueError, "invalid OHLC"):
            detect_tbs_events(candles, qualified_crt())


if __name__ == "__main__":
    unittest.main()
