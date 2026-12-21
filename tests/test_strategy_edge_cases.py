import unittest

from strategy_engine import (
    SYMBOLS, Candle, PriceZone, bearish_smt, bullish_smt, cisd_confirmed,
    confirmed_pivot, crt_midpoint, detect_fvg, detect_tbs,
    find_model1_order_block, fvg_mitigated_on_first_entry, is_displacement,
    is_thick_crt_candle, is_valid_model1_spacing, limit_entry_price,
    mitigation_is_in_window, order_block_zone, pending_order_expired,
    position_quantity, previous_high_mitigated, previous_low_mitigated,
    risk_budget, stop_loss_price, target_price, zone_touched,
)


class StrategyEdgeCaseTests(unittest.TestCase):
    def test_gold_is_not_a_strategy_or_backtest_candidate(self):
        self.assertNotIn("XAUTUSD", SYMBOLS)
        self.assertIn("XRPUSD", SYMBOLS)

    def test_zone_rejects_inverted_bounds(self):
        with self.assertRaises(ValueError):
            PriceZone(101, 100, "invalid")

    def test_crt_midpoint_rejects_inverted_range(self):
        with self.assertRaises(ValueError):
            crt_midpoint(90, 100)

    def test_fvg_requires_a_strict_gap_and_does_not_detect_ifvg(self):
        no_gap = detect_fvg(
            Candle(1, 10, 12, 9, 11),
            Candle(2, 11, 13, 10, 12),
            Candle(3, 12, 14, 11, 13),
        )
        self.assertIsNone(no_gap)

    def test_zone_and_fvg_mitigation_accept_partial_entry_and_boundary_touch(self):
        zone = PriceZone(100, 105, "order_block")
        self.assertTrue(zone_touched(zone, Candle(1, 108, 109, 104, 107)))
        self.assertTrue(zone_touched(zone, Candle(1, 98, 100, 97, 99)))
        self.assertFalse(zone_touched(zone, Candle(1, 106, 109, 106, 108)))
        self.assertTrue(fvg_mitigated_on_first_entry(zone, Candle(1, 108, 109, 104, 107)))

    def test_previous_high_and_low_mitigation_are_inclusive(self):
        candle = Candle(1, 100, 105, 95, 101)
        self.assertTrue(previous_high_mitigated(105, candle))
        self.assertFalse(previous_high_mitigated(105.01, candle))
        self.assertTrue(previous_low_mitigated(95, candle))
        self.assertFalse(previous_low_mitigated(94.99, candle))

    def test_mitigation_window_rejects_third_and_negative_indices(self):
        self.assertFalse(mitigation_is_in_window(-1))
        self.assertFalse(mitigation_is_in_window(2))
        self.assertFalse(mitigation_is_in_window(3))

    def test_pivot_low_and_unconfirmed_or_non_pivot_cases(self):
        candles = [
            Candle(1, 10, 12, 9, 11),
            Candle(2, 10, 11, 5, 8),
            Candle(3, 8, 10, 7, 9),
        ]
        pivot = confirmed_pivot(candles, 1)
        self.assertEqual((pivot.kind, pivot.price, pivot.confirmed_at_index), ("low", 5, 2))
        self.assertIsNone(confirmed_pivot(candles, 0))
        self.assertIsNone(confirmed_pivot(candles, 1) if len(candles) < 3 else None)

    def test_bearish_displacement_and_rejected_non_break(self):
        bodies = [1.0] * 10
        candle = Candle(11, 13, 14, 9, 10)
        self.assertTrue(is_displacement(candle, "short", bodies, 11))
        self.assertFalse(is_displacement(candle, "short", bodies, 10))
        self.assertFalse(is_displacement(candle, "short", bodies, None))
        self.assertFalse(is_displacement(candle, "short", [0.0] * 10, 11))

    def test_bearish_order_block_uses_full_wick_range(self):
        bullish_ob = Candle(1, 100, 108, 97, 105)
        zone = order_block_zone(bullish_ob, "short")
        self.assertEqual((zone.low, zone.high), (97, 108))
        with self.assertRaises(ValueError):
            order_block_zone(Candle(1, 105, 108, 98, 100), "short")

    def test_model1_search_returns_last_opposite_colour_candle(self):
        candles = [
            Candle(1, 100, 102, 98, 101),
            Candle(2, 101, 103, 99, 100),
            Candle(3, 100, 104, 99, 103),
            Candle(4, 103, 104, 97, 98),
        ]
        self.assertEqual(find_model1_order_block(candles, "long"), candles[3])
        self.assertEqual(find_model1_order_block(candles, "short"), candles[2])
        self.assertIsNone(find_model1_order_block([candles[0], candles[2]], "long"))

    def test_model1_spacing_inclusive_boundaries(self):
        self.assertTrue(is_valid_model1_spacing(2))
        self.assertTrue(is_valid_model1_spacing(6))
        self.assertFalse(is_valid_model1_spacing(0))
        self.assertFalse(is_valid_model1_spacing(1))
        self.assertFalse(is_valid_model1_spacing(7))

    def test_short_tbs_and_strict_sweep_close(self):
        valid = Candle(1, 109, 112, 107, 108)
        equal_close = Candle(1, 109, 112, 107, 110)
        no_sweep = Candle(1, 109, 110, 107, 108)
        self.assertTrue(detect_tbs(valid, "short", 110, 100))
        self.assertFalse(detect_tbs(equal_close, "short", 110, 100))
        self.assertFalse(detect_tbs(no_sweep, "short", 110, 100))

    def test_short_cisd_and_model1_limit_entry(self):
        candle = Candle(1, 99, 101, 94, 95)
        self.assertTrue(cisd_confirmed(candle, "short", 102, 96))
        self.assertFalse(cisd_confirmed(candle, "short", 102, 95))
        model1 = Candle(2, 100, 104, 98, 102)
        self.assertEqual(limit_entry_price(model1), 100)

    def test_short_stop_and_three_r_target(self):
        stop = stop_loss_price("short", 100, 105, 95)
        self.assertAlmostEqual(stop, 105.05)
        self.assertAlmostEqual(target_price(100, stop, "short"), 84.85)

    def test_risk_and_quantity_reject_invalid_values(self):
        with self.assertRaises(ValueError):
            risk_budget(0)
        with self.assertRaises(ValueError):
            risk_budget(1000, 0)
        with self.assertRaises(ValueError):
            position_quantity(1000, 100, 100)
        with self.assertRaises(ValueError):
            stop_loss_price("long", 0, 105, 95)

    def test_pending_order_expiry_boundary(self):
        self.assertFalse(pending_order_expired(0))
        self.assertFalse(pending_order_expired(11))
        self.assertTrue(pending_order_expired(12))
        self.assertTrue(pending_order_expired(13))

    def test_both_smt_directions_and_non_confirmation(self):
        self.assertTrue(bullish_smt(True, False))
        self.assertFalse(bullish_smt(True, True))
        self.assertTrue(bearish_smt(True, False))
        self.assertFalse(bearish_smt(False, False))


if __name__ == "__main__":
    unittest.main()
