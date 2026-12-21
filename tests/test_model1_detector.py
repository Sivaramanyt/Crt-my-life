"""Tests for the closed-candle Model #1 detector."""
import unittest

from strategy_engine import Candle
from tbs_detector import TBSEvent, FIFTEEN_MINUTE_SECONDS
from model1_detector import detect_model1_for_displacement


def candle(index, open_, high, low, close):
    return Candle(index * FIFTEEN_MINUTE_SECONDS, open_, high, low, close)


def valid_long_series(model1_index=3):
    rows = [candle(0, 100, 101, 98, 100)]  # TBS candle
    for index in range(1, 14):
        if index == model1_index:
            rows.append(candle(index, 101, 102, 99, 100))  # bearish Model #1
        else:
            rows.append(candle(index, 100, 102, 99, 101))  # bullish
    rows.append(candle(14, 100, 103, 99, 102))  # displacement above swing 101
    return rows


def tbs_event():
    return TBSEvent("long", 0, 0, 0, 110, 90)


class Model1DetectorTests(unittest.TestCase):
    def test_finds_last_opposite_colour_candle_with_two_candle_gap(self):
        result = detect_model1_for_displacement(valid_long_series(), tbs_event(), 14, 101)
        self.assertIsNotNone(result)
        self.assertEqual(result.model1_index, 3)
        self.assertEqual(result.candles_between_tbs_and_model1, 2)

    def test_spacing_of_one_candle_is_rejected(self):
        self.assertIsNone(detect_model1_for_displacement(
            valid_long_series(model1_index=2), tbs_event(), 14, 101
        ))

    def test_spacing_of_seven_candles_is_rejected(self):
        self.assertIsNone(detect_model1_for_displacement(
            valid_long_series(model1_index=8), tbs_event(), 14, 101
        ))

    def test_last_opposite_colour_candle_is_selected(self):
        rows = valid_long_series()
        rows[10] = candle(10, 101, 102, 99, 100)  # later bearish candle
        result = detect_model1_for_displacement(rows, tbs_event(), 14, 101)
        self.assertEqual(result.model1_index, 10)
        self.assertEqual(result.candles_between_tbs_and_model1, 9)
        # Later candle is last, but its TBS spacing is invalid, so no setup.
        self.assertIsNone(result)

    def test_displacement_without_structure_close_is_rejected(self):
        rows = valid_long_series()
        rows[14] = candle(14, 100, 101, 99, 100.5)
        self.assertIsNone(detect_model1_for_displacement(rows, tbs_event(), 14, 101))

    def test_gap_is_rejected(self):
        rows = valid_long_series()
        rows[7] = Candle(rows[7].time + FIFTEEN_MINUTE_SECONDS, 100, 102, 99, 101)
        with self.assertRaisesRegex(ValueError, "data gap"):
            detect_model1_for_displacement(rows, tbs_event(), 14, 101)

    def test_short_model1_and_displacement(self):
        rows = [candle(0, 100, 102, 99, 100)]
        for index in range(1, 14):
            if index == 3:
                rows.append(candle(index, 100, 102, 99, 101))  # bullish Model #1
            else:
                rows.append(candle(index, 100, 101, 98, 99))  # bearish
        rows.append(candle(14, 100, 101, 97, 98))  # bearish close below swing 99
        event = TBSEvent("short", 0, 0, 0, 110, 90)
        result = detect_model1_for_displacement(rows, event, 14, 99)
        self.assertIsNotNone(result)
        self.assertEqual(result.side, "short")
        self.assertEqual(result.model1_index, 3)

    def test_invalid_tbs_index_is_rejected(self):
        bad = TBSEvent("long", 99, 0, 0, 110, 90)
        with self.assertRaisesRegex(ValueError, "outside"):
            detect_model1_for_displacement(valid_long_series(), bad, 14, 101)


if __name__ == "__main__":
    unittest.main()
