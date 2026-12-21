import unittest

from backtest_integration import pending_order_from_confirmed_cisd
from strategy_engine import Candle


class ConfirmedCisdIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.model1_long = Candle(900, 100, 101, 98, 99)
        self.cisd_long = Candle(3600, 100, 103, 99, 102)
        self.long_sequence = [
            Candle(1800, 99, 100, 98, 99.5),
            Candle(2700, 99.5, 101, 99, 100.5),
            self.cisd_long,
        ]

    def test_confirmed_long_cisd_creates_model1_open_order(self):
        order = pending_order_from_confirmed_cisd(
            "XRPUSD", "long", self.model1_long,
            self.cisd_long, self.long_sequence,
        )
        self.assertEqual(order.side, "long")
        self.assertEqual(order.limit_price, 100)
        self.assertEqual(order.created_at, 3600)

    def test_unconfirmed_cisd_creates_no_order(self):
        no_break = Candle(3600, 99, 100.5, 98, 100.5)
        sequence = [*self.long_sequence[:-1], no_break]
        self.assertIsNone(pending_order_from_confirmed_cisd(
            "XRPUSD", "long", self.model1_long, no_break, sequence
        ))

    def test_gold_is_rejected(self):
        with self.assertRaises(ValueError):
            pending_order_from_confirmed_cisd(
                "XAUTUSD", "long", self.model1_long,
                self.cisd_long, self.long_sequence,
            )

    def test_gap_in_closed_candles_is_rejected(self):
        gap_sequence = [
            self.long_sequence[0],
            self.long_sequence[2],
        ]
        with self.assertRaisesRegex(ValueError, "gap"):
            pending_order_from_confirmed_cisd(
                "XRPUSD", "long", self.model1_long,
                self.cisd_long, gap_sequence,
            )

    def test_sequence_must_end_with_cisd(self):
        with self.assertRaisesRegex(ValueError, "final subsequent"):
            pending_order_from_confirmed_cisd(
                "XRPUSD", "long", self.model1_long,
                self.cisd_long, self.long_sequence[:-1],
            )

    def test_long_model1_must_be_bearish(self):
        bullish_model1 = Candle(900, 98, 102, 97, 101)
        with self.assertRaisesRegex(ValueError, "bearish"):
            pending_order_from_confirmed_cisd(
                "XRPUSD", "long", bullish_model1,
                self.cisd_long, self.long_sequence,
            )

    def test_short_cisd_creates_short_order(self):
        model1 = Candle(900, 100, 102, 99, 101)
        cisd = Candle(1800, 100, 101, 97, 98)
        order = pending_order_from_confirmed_cisd(
            "XRPUSD", "short", model1, cisd, [cisd]
        )
        self.assertEqual(order.side, "short")
        self.assertEqual(order.limit_price, 100)
        self.assertEqual(order.created_at, 1800)


if __name__ == "__main__":
    unittest.main()
