import unittest

from backtest_simulator import Candle as SimCandle, PendingLimitOrder
from backtest_trade import build_filled_trade_levels
from strategy_engine import Candle


class FilledTradeRiskLevelTests(unittest.TestCase):
    def test_long_fill_uses_model1_wick_stop_and_three_r_target(self):
        order = PendingLimitOrder("long", 100, 1800)
        model1 = Candle(900, 100, 102, 98, 99)
        fill = SimCandle(2700, 100.5, 101, 99.9, 100)
        levels = build_filled_trade_levels(order, fill, model1)
        self.assertEqual(levels.side, "long")
        self.assertEqual(levels.filled_at, 2700)
        self.assertEqual(levels.entry_price, 100)
        self.assertAlmostEqual(levels.stop_price, 97.95)
        self.assertAlmostEqual(levels.risk_per_unit, 2.05)
        self.assertAlmostEqual(levels.target_price, 106.15)

    def test_short_fill_uses_model1_wick_stop_and_three_r_target(self):
        order = PendingLimitOrder("short", 100, 900)
        model1 = Candle(0, 100, 102, 98, 101)
        fill = SimCandle(1800, 99.5, 100.01, 98, 99)
        levels = build_filled_trade_levels(order, fill, model1)
        self.assertEqual(levels.side, "short")
        self.assertEqual(levels.entry_price, 100)
        self.assertAlmostEqual(levels.stop_price, 102.05)
        self.assertAlmostEqual(levels.risk_per_unit, 2.05)
        self.assertAlmostEqual(levels.target_price, 93.85)

    def test_touch_only_candle_does_not_create_trade(self):
        order = PendingLimitOrder("long", 100, 900)
        model1 = Candle(0, 100, 102, 98, 99)
        touch = SimCandle(1800, 101, 103, 100, 102)
        self.assertIsNone(build_filled_trade_levels(order, touch, model1))

    def test_creation_candle_cannot_create_trade(self):
        order = PendingLimitOrder("long", 100, 900)
        model1 = Candle(0, 100, 102, 98, 99)
        same_time = SimCandle(900, 101, 103, 90, 102)
        self.assertIsNone(build_filled_trade_levels(order, same_time, model1))

    def test_limit_must_match_model1_open(self):
        order = PendingLimitOrder("long", 99, 900)
        model1 = Candle(0, 100, 102, 98, 99)
        fill = SimCandle(1800, 100, 101, 98, 99)
        with self.assertRaisesRegex(ValueError, "Model #1 open"):
            build_filled_trade_levels(order, fill, model1)

    def test_model1_colour_must_match_direction(self):
        order = PendingLimitOrder("long", 100, 900)
        bullish = Candle(0, 99, 102, 98, 101)
        fill = SimCandle(1800, 101, 102, 99, 100)
        with self.assertRaisesRegex(ValueError, "bearish"):
            build_filled_trade_levels(order, fill, bullish)


if __name__ == "__main__":
    unittest.main()
