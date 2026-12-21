import unittest

from strategy_engine import (\n    order_block_zone,
    Candle, PriceZone, bearish_smt, bullish_smt, cisd_confirmed,
    confirmed_pivot, crt_midpoint, detect_fvg, detect_tbs,
    fvg_mitigated_on_first_entry, is_displacement, is_thick_crt_candle,
    is_valid_model1_spacing, mitigation_is_in_window, pending_order_expired,
    position_quantity, risk_budget, stop_loss_price, target_price,
)


class StrategyEngineTests(unittest.TestCase):
    def test_thick_crt_requires_body_larger_than_both_wicks(self):
        self.assertTrue(is_thick_crt_candle(Candle(1, 10, 14, 9, 13)))
        self.assertFalse(is_thick_crt_candle(Candle(1, 10, 14, 9, 12)))

    def test_crt_midpoint(self):
        self.assertEqual(crt_midpoint(110, 90), 100)

    def test_order_block_zone_uses_full_wick_to_wick_range(self):
        bearish_ob = Candle(1, 105, 108, 98, 100)
        zone = order_block_zone(bearish_ob, "long")
        self.assertEqual((zone.low, zone.high, zone.kind), (98, 108, "long_order_block"))

    def test_order_block_rejects_wrong_candle_colour(self):
        with self.assertRaises(ValueError):
            order_block_zone(Candle(1, 100, 105, 99, 104), "long")

    def test_bullish_and_bearish_fvg(self):
        bullish = detect_fvg(Candle(1, 10, 11, 9, 10), Candle(2, 10, 13, 10, 12), Candle(3, 13, 15, 12, 14))
        bearish = detect_fvg(Candle(1, 11, 12, 10, 11), Candle(2, 11, 12, 8, 9), Candle(3, 8, 9, 6, 7))
        self.assertEqual((bullish.low, bullish.high, bullish.kind), (11, 12, "bullish_fvg"))
        self.assertEqual((bearish.low, bearish.high, bearish.kind), (9, 10, "bearish_fvg"))

    def test_first_fvg_entry_does_not_require_full_fill(self):
        zone = PriceZone(100, 105, "bullish_fvg")
        self.assertTrue(fvg_mitigated_on_first_entry(zone, Candle(1, 108, 109, 104, 107)))

    def test_mitigation_only_first_or_second_4h_candle(self):
        self.assertTrue(mitigation_is_in_window(0))
        self.assertTrue(mitigation_is_in_window(1))
        self.assertFalse(mitigation_is_in_window(2))

    def test_three_candle_pivot_confirms_after_right_candle(self):
        candles = [Candle(1, 10, 11, 9, 10), Candle(2, 10, 15, 9, 11), Candle(3, 11, 12, 8, 10)]
        pivot = confirmed_pivot(candles, 1)
        self.assertEqual((pivot.kind, pivot.price, pivot.confirmed_at_index), ("high", 15, 2))
        self.assertIsNone(confirmed_pivot(candles[:2], 1))

    def test_displacement_needs_ten_bodies_and_structure_break(self):
        candle = Candle(11, 10, 14, 9, 13)
        bodies = [1.0] * 10
        self.assertTrue(is_displacement(candle, "long", bodies, 12))
        self.assertFalse(is_displacement(candle, "long", bodies[:9], 12))
        self.assertFalse(is_displacement(candle, "long", bodies, 13))

    def test_tbs_requires_sweep_and_close_back_inside(self):
        long_candle = Candle(1, 101, 103, 98, 102)
        invalid_long = Candle(1, 101, 103, 98, 99)
        self.assertTrue(detect_tbs(long_candle, "long", 110, 100))
        self.assertFalse(detect_tbs(invalid_long, "long", 110, 100))

    def test_model1_spacing(self):
        self.assertFalse(is_valid_model1_spacing(1))
        self.assertTrue(is_valid_model1_spacing(2))
        self.assertTrue(is_valid_model1_spacing(6))
        self.assertFalse(is_valid_model1_spacing(7))

    def test_cisd_body_close(self):
        self.assertTrue(cisd_confirmed(Candle(1, 102, 106, 101, 105), "long", 104, 99))
        self.assertFalse(cisd_confirmed(Candle(1, 102, 106, 101, 104), "long", 104, 99))

    def test_stop_target_and_compounding_risk(self):
        stop = stop_loss_price("long", 100, 105, 98)
        self.assertAlmostEqual(stop, 97.95)
        self.assertAlmostEqual(target_price(100, stop, "long"), 106.15)
        self.assertEqual(risk_budget(1000), 10)
        self.assertEqual(risk_budget(1100), 11)
        self.assertAlmostEqual(position_quantity(1000, 100, stop), 10 / 2.05)

    def test_pending_expiry_and_smt(self):
        self.assertFalse(pending_order_expired(11))
        self.assertTrue(pending_order_expired(12))
        self.assertTrue(bullish_smt(True, False))
        self.assertFalse(bearish_smt(True, True))


if __name__ == "__main__":
    unittest.main()
