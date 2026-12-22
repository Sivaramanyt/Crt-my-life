from __future__ import annotations

import unittest

from key_level_detector import detect_4h_key_levels
from strategy_engine import Candle


INTERVAL = 4 * 60 * 60


def candle(index, open_, high, low, close, volume=1):
    return Candle(index * INTERVAL, open_, high, low, close, volume)


class AutomaticKeyLevelTests(unittest.TestCase):
    def test_previous_high_and_low_become_available_on_next_close(self):
        candles = [
            candle(0, 10, 12, 8, 11),
            candle(1, 11, 13, 9, 10),
        ]
        levels = detect_4h_key_levels(candles)
        self.assertEqual(len(levels), 2)
        self.assertEqual(
            [(item.kind, item.zone.low, item.available_from_index) for item in levels],
            [("previous_high", 12, 1), ("previous_low", 8, 1)],
        )

    def test_bullish_fvg_is_available_only_after_third_candle_closes(self):
        candles = [
            candle(0, 10, 11, 9, 10.5),
            candle(1, 12, 14, 12, 13),
            candle(2, 13, 15, 11.5, 14),
        ]
        levels = detect_4h_key_levels(candles)
        fvg = [item for item in levels if item.kind == "fvg"]
        self.assertEqual(len(fvg), 1)
        self.assertEqual(fvg[0].zone.low, 11)
        self.assertEqual(fvg[0].zone.high, 11.5)
        self.assertEqual(fvg[0].available_from_index, 2)

    def test_order_block_requires_confirmed_displacement(self):
        candles = [
            candle(0, 100, 100.2, 99.8, 100.1),
            candle(1, 100.1, 100.3, 99.9, 100),
            candle(2, 100, 100.2, 99.8, 100.1),
            candle(3, 100.1, 100.3, 99.9, 100),
            candle(4, 100, 100.2, 99.8, 100.1),
            candle(5, 100.1, 100.3, 99.9, 100),
            candle(6, 100, 100.2, 99.8, 100.1),
            candle(7, 100.1, 100.3, 99.9, 100),
            candle(8, 100, 100.2, 99.8, 100.1),
            candle(9, 100.1, 100.3, 99.9, 100),
            candle(10, 100, 105, 99.8, 100.2),
            candle(11, 100.5, 102, 99.9, 100.3),
            candle(12, 100.3, 111, 100, 110),
        ]
        levels = detect_4h_key_levels(candles)
        obs = [item for item in levels if item.kind == "order_block"]
        self.assertEqual(len(obs), 1)
        self.assertEqual(obs[0].zone.low, 99.9)
        self.assertEqual(obs[0].zone.high, 102)
        self.assertEqual(obs[0].zone.kind, "long_order_block")
        self.assertEqual(obs[0].available_from_index, 12)

    def test_gap_is_rejected_instead_of_bridged(self):
        candles = [
            candle(0, 10, 12, 8, 11),
            Candle(2 * INTERVAL, 11, 13, 9, 10),
        ]
        with self.assertRaisesRegex(ValueError, "contiguous"):
            detect_4h_key_levels(candles)

    def test_invalid_ohlc_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "invalid OHLC"):
            detect_4h_key_levels([candle(0, 10, 9, 8, 10)])

    def test_negative_volume_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "volume"):
            detect_4h_key_levels([candle(0, 10, 12, 8, 11, -1)])

    def test_inverse_fvg_is_not_created(self):
        candles = [
            candle(0, 14, 15, 13, 14),
            candle(1, 13, 14, 11, 12),
            candle(2, 12, 13, 10, 11),
        ]
        levels = detect_4h_key_levels(candles)
        self.assertFalse(any(item.kind == "fvg" for item in levels))


if __name__ == "__main__":
    unittest.main()
