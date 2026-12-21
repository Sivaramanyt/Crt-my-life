import unittest

from backtest_integration import pending_order_from_cisd_event
from backtest_simulator import Candle as SimCandle, limit_order_filled, pending_order_expired
from cisd_detector import CISDEvent
from model1_detector import Model1Event
from strategy_engine import Candle


class CisdEventEntryIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.candles = [
            Candle(0, 99, 100, 98, 99),
            Candle(900, 100, 101, 98, 99),       # bearish Model #1
            Candle(1800, 99, 100, 98, 99.5),
            Candle(2700, 99.5, 103, 99, 102),    # displacement
            Candle(3600, 102, 104, 101, 103),    # close above Model #1 high
        ]
        self.model1 = Model1Event(
            side="long",
            tbs_index=0,
            model1_index=1,
            displacement_index=3,
            candles_between_tbs_and_model1=0,
            model1_candle=self.candles[1],
            displacement_time=2700,
            confirmed_swing_level=101,
        )
        self.cisd = CISDEvent(
            side="long",
            model1_index=1,
            displacement_index=3,
            cisd_index=4,
            cisd_time=3600,
            model1_high=101,
            model1_low=98,
        )

    def test_detector_events_create_model1_open_limit_after_cisd(self):
        order = pending_order_from_cisd_event(
            "XRPUSD", self.candles, self.model1, self.cisd
        )
        self.assertEqual(order.side, "long")
        self.assertEqual(order.limit_price, 100)
        self.assertEqual(order.created_at, 3600)
        self.assertFalse(limit_order_filled(
            order, SimCandle(3600, 100, 102, 90, 99)
        ))
        self.assertTrue(limit_order_filled(
            order, SimCandle(4500, 101, 102, 99.9, 100)
        ))

    def test_short_event_creates_short_limit(self):
        candles = [
            Candle(0, 101, 102, 100, 101),
            Candle(900, 100, 102, 99, 101),  # bullish Model #1
            Candle(1800, 101, 102, 100, 101),
            Candle(2700, 101, 102, 97, 98),
        ]
        model1 = Model1Event(
            side="short", tbs_index=0, model1_index=1,
            displacement_index=2, candles_between_tbs_and_model1=0,
            model1_candle=candles[1], displacement_time=1800,
            confirmed_swing_level=99,
        )
        cisd = CISDEvent(
            side="short", model1_index=1, displacement_index=2,
            cisd_index=3, cisd_time=2700, model1_high=102, model1_low=99,
        )
        order = pending_order_from_cisd_event("XRPUSD", candles, model1, cisd)
        self.assertEqual((order.side, order.limit_price, order.created_at),
                         ("short", 100, 2700))

    def test_mismatched_event_index_is_rejected(self):
        bad = CISDEvent(
            side="long", model1_index=1, displacement_index=2,
            cisd_index=4, cisd_time=3600, model1_high=101, model1_low=98,
        )
        with self.assertRaisesRegex(ValueError, "displacement index"):
            pending_order_from_cisd_event("XRPUSD", self.candles, self.model1, bad)

    def test_event_side_mismatch_is_rejected(self):
        bad = CISDEvent(
            side="short", model1_index=1, displacement_index=3,
            cisd_index=4, cisd_time=3600, model1_high=101, model1_low=98,
        )
        with self.assertRaisesRegex(ValueError, "side"):
            pending_order_from_cisd_event("XRPUSD", self.candles, self.model1, bad)

    def test_gap_between_model1_and_cisd_is_rejected(self):
        gap = list(self.candles)
        gap[2] = Candle(2700, 99, 100, 98, 99.5)
        gap[3] = Candle(3600, 99.5, 103, 99, 102)
        gap[4] = Candle(4500, 102, 104, 101, 103)
        bad_model1 = Model1Event(
            side="long", tbs_index=0, model1_index=1, displacement_index=3,
            candles_between_tbs_and_model1=0, model1_candle=gap[1],
            displacement_time=3600, confirmed_swing_level=101,
        )
        bad_cisd = CISDEvent(
            side="long", model1_index=1, displacement_index=3,
            cisd_index=4, cisd_time=4500, model1_high=101, model1_low=98,
        )
        with self.assertRaisesRegex(ValueError, "gap"):
            pending_order_from_cisd_event("XRPUSD", gap, bad_model1, bad_cisd)

    def test_gold_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "approved"):
            pending_order_from_cisd_event("XAUTUSD", self.candles, self.model1, self.cisd)

    def test_existing_pending_expiry_remains_twelve_candles(self):
        self.assertFalse(pending_order_expired(11))
        self.assertTrue(pending_order_expired(12))


if __name__ == "__main__":
    unittest.main()
