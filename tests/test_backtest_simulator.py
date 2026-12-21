import unittest

from backtest_simulator import (
    Candle,
    PendingLimitOrder,
    limit_order_filled,
    pending_order_expired,
)


class ConservativeLimitFillTests(unittest.TestCase):
    def test_long_requires_strict_penetration_below_limit(self):
        order = PendingLimitOrder("long", 100.0, 900)
        self.assertFalse(limit_order_filled(order, Candle(1800, 101, 103, 100, 102)))
        self.assertTrue(limit_order_filled(order, Candle(1800, 101, 103, 99.99, 102)))

    def test_short_requires_strict_penetration_above_limit(self):
        order = PendingLimitOrder("short", 100.0, 900)
        self.assertFalse(limit_order_filled(order, Candle(1800, 99, 100, 97, 98)))
        self.assertTrue(limit_order_filled(order, Candle(1800, 99, 100.01, 97, 98)))

    def test_creation_candle_cannot_fill(self):
        order = PendingLimitOrder("long", 100.0, 900)
        self.assertFalse(limit_order_filled(order, Candle(900, 101, 103, 90, 102)))

    def test_expiry_occurs_after_twelve_subsequent_closed_candles(self):
        self.assertFalse(pending_order_expired(11))
        self.assertTrue(pending_order_expired(12))

    def test_invalid_candle_is_rejected(self):
        order = PendingLimitOrder("long", 100.0, 900)
        with self.assertRaises(ValueError):
            limit_order_filled(order, Candle(1800, 101, 99, 100, 102))


if __name__ == "__main__":
    unittest.main()
