"""Tests for the closed-candle CISD detector."""
import unittest

from strategy_engine import Candle
from tbs_detector import FIFTEEN_MINUTE_SECONDS
from model1_detector import Model1Event
from cisd_detector import detect_cisd_after_model1


def candle(index, open_, high, low, close):
    return Candle(index * FIFTEEN_MINUTE_SECONDS, open_, high, low, close)


def model1_event(rows, side="long", model1_index=3, displacement_index=14):
    return Model1Event(
        side=side,
        tbs_index=0,
        model1_index=model1_index,
        displacement_index=displacement_index,
        candles_between_tbs_and_model1=model1_index - 1,
        model1_candle=rows[model1_index],
        displacement_time=rows[displacement_index].time,
        confirmed_swing_level=101.0 if side == "long" else 99.0,
    )


class CISDDetectorTests(unittest.TestCase):
    def test_long_cisd_requires_close_above_model1_high(self):
        rows = [candle(i, 100, 102, 99, 101) for i in range(17)]
        rows[3] = candle(3, 101, 103, 99, 100)  # bearish Model #1
        rows[14] = candle(14, 100, 104, 99, 103)  # displacement
        rows[15] = candle(15, 102, 104, 100, 103.5)  # closes above 103
        result = detect_cisd_after_model1(rows, model1_event(rows))
        self.assertIsNotNone(result)
        self.assertEqual(result.cisd_index, 15)
        self.assertEqual(result.side, "long")

    def test_long_wick_above_model1_high_without_close_is_not_cisd(self):
        rows = [candle(i, 100, 102, 99, 101) for i in range(16)]
        rows[3] = candle(3, 101, 103, 99, 100)
        rows[14] = candle(14, 100, 104, 99, 103)
        rows[15] = candle(15, 102, 104, 101, 102.5)
        self.assertIsNone(detect_cisd_after_model1(rows, model1_event(rows)))

    def test_short_cisd_requires_close_below_model1_low(self):
        rows = [candle(i, 100, 101, 98, 99) for i in range(17)]
        rows[3] = candle(3, 99, 102, 98, 101)  # bullish Model #1
        rows[14] = candle(14, 100, 101, 96, 97)  # displacement
        rows[15] = candle(15, 99, 100, 96, 97)  # closes below 98
        result = detect_cisd_after_model1(rows, model1_event(rows, "short"))
        self.assertIsNotNone(result)
        self.assertEqual(result.cisd_index, 15)
        self.assertEqual(result.side, "short")

    def test_displacement_candle_cannot_also_be_cisd(self):
        rows = [candle(i, 100, 102, 99, 101) for i in range(15)]
        rows[3] = candle(3, 101, 103, 99, 100)
        rows[14] = candle(14, 100, 105, 99, 104)
        self.assertIsNone(detect_cisd_after_model1(rows, model1_event(rows)))

    def test_first_qualifying_cisd_is_returned(self):
        rows = [candle(i, 100, 102, 99, 101) for i in range(18)]
        rows[3] = candle(3, 101, 103, 99, 100)
        rows[14] = candle(14, 100, 104, 99, 103)
        rows[15] = candle(15, 102, 104, 100, 104)
        rows[16] = candle(16, 103, 105, 101, 104.5)
        result = detect_cisd_after_model1(rows, model1_event(rows))
        self.assertEqual(result.cisd_index, 15)

    def test_gap_is_rejected(self):
        rows = [candle(i, 100, 102, 99, 101) for i in range(16)]
        rows[3] = candle(3, 101, 103, 99, 100)
        rows[14] = candle(14, 100, 104, 99, 103)
        rows[8] = Candle(rows[8].time + FIFTEEN_MINUTE_SECONDS, 100, 102, 99, 101)
        with self.assertRaisesRegex(ValueError, "data gap"):
            detect_cisd_after_model1(rows, model1_event(rows))

    def test_mismatched_model1_event_is_rejected(self):
        rows = [candle(i, 100, 102, 99, 101) for i in range(16)]
        rows[3] = candle(3, 101, 103, 99, 100)
        rows[14] = candle(14, 100, 104, 99, 103)
        bad = model1_event(rows)
        bad = Model1Event(
            side=bad.side, tbs_index=bad.tbs_index, model1_index=bad.model1_index,
            displacement_index=bad.displacement_index,
            candles_between_tbs_and_model1=bad.candles_between_tbs_and_model1,
            model1_candle=candle(3, 101, 104, 99, 100),
            displacement_time=bad.displacement_time,
            confirmed_swing_level=bad.confirmed_swing_level,
        )
        with self.assertRaisesRegex(ValueError, "does not match"):
            detect_cisd_after_model1(rows, bad)


if __name__ == "__main__":
    unittest.main()
