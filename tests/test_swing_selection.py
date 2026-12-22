from __future__ import annotations

import unittest

from strategy_engine import Candle
from swing_selection import precompute_confirmed_swings, select_confirmed_swing


class SwingSelectionTests(unittest.TestCase):
    def test_long_selects_most_recent_confirmed_swing_high(self):
        candles = [
            Candle(0, 10, 11, 9, 10),
            Candle(1, 10, 15, 9, 11),
            Candle(2, 11, 12, 8, 10),
            Candle(3, 10, 12, 9, 11),
            Candle(4, 11, 16, 10, 12),
            Candle(5, 12, 13, 9, 11),
            Candle(6, 11, 12, 10, 11),
        ]
        pivot = select_confirmed_swing(candles, 6, "long")
        self.assertIsNotNone(pivot)
        self.assertEqual((pivot.index, pivot.price, pivot.kind, pivot.confirmed_at_index),
                         (4, 16, "high", 5))

    def test_short_selects_most_recent_confirmed_swing_low(self):
        candles = [
            Candle(0, 10, 12, 9, 10),
            Candle(1, 10, 11, 5, 9),
            Candle(2, 9, 12, 8, 10),
            Candle(3, 10, 11, 7, 9),
            Candle(4, 9, 10, 4, 8),
            Candle(5, 8, 10, 7, 9),
            Candle(6, 9, 11, 8, 10),
        ]
        pivot = select_confirmed_swing(candles, 6, "short")
        self.assertIsNotNone(pivot)
        self.assertEqual((pivot.index, pivot.price, pivot.kind, pivot.confirmed_at_index),
                         (4, 4, "low", 5))

    def test_pivot_confirmed_on_displacement_candle_is_excluded(self):
        candles = [
            Candle(0, 10, 11, 9, 10),
            Candle(1, 10, 15, 9, 11),
            Candle(2, 11, 12, 8, 10),
        ]
        self.assertIsNone(select_confirmed_swing(candles, 2, "long"))

    def test_unconfirmed_last_pivot_is_not_used(self):
        candles = [
            Candle(0, 10, 11, 9, 10),
            Candle(1, 10, 15, 9, 11),
        ]
        self.assertIsNone(select_confirmed_swing(candles, 1, "long"))

    def test_wrong_direction_pivot_is_ignored(self):
        candles = [
            Candle(0, 10, 11, 9, 10),
            Candle(1, 10, 15, 9, 11),
            Candle(2, 11, 12, 8, 10),
        ]
        self.assertIsNone(select_confirmed_swing(candles, 2, "short"))

    def test_no_pivot_returns_none(self):
        candles = [
            Candle(0, 10, 11, 9, 10),
            Candle(1, 10, 11, 9, 10),
            Candle(2, 10, 11, 9, 10),
            Candle(3, 10, 11, 9, 10),
        ]
        self.assertIsNone(select_confirmed_swing(candles, 3, "long"))

    def test_invalid_inputs_rejected(self):
        candles = [Candle(0, 10, 11, 9, 10)]
        with self.assertRaisesRegex(ValueError, "side"):
            select_confirmed_swing(candles, 0, "up")
        with self.assertRaisesRegex(ValueError, "outside"):
            select_confirmed_swing(candles, 2, "long")
        with self.assertRaisesRegex(ValueError, "integer"):
            select_confirmed_swing(candles, True, "long")


    def test_precomputed_swing_cache_matches_backward_scan_without_lookahead(self):
        candles = [
            Candle(0, 10, 11, 9, 10),
            Candle(1, 10, 15, 9, 11),
            Candle(2, 11, 12, 8, 10),
            Candle(3, 10, 12, 9, 11),
            Candle(4, 11, 16, 10, 12),
            Candle(5, 12, 13, 9, 11),
            Candle(6, 11, 12, 10, 11),
        ]
        cache = precompute_confirmed_swings(candles)
        for index in range(len(candles)):
            for side in ("long", "short"):
                self.assertEqual(
                    select_confirmed_swing(candles, index, side),
                    select_confirmed_swing(candles, index, side, confirmed_swings=cache),
                )

    def test_precomputed_swing_cache_rejects_wrong_length(self):
        candles = [Candle(0, 10, 11, 9, 10)]
        with self.assertRaisesRegex(ValueError, "length"):
            select_confirmed_swing(candles, 0, "long", confirmed_swings=())


if __name__ == "__main__":
    unittest.main()
