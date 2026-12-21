import unittest

from backtest_simulator import Candle
from backtest_trade import FilledTradeLevels
from backtest_trade_management import (
    initial_trade_management_state,
    process_trade_candle,
)


class TradeManagementTests(unittest.TestCase):
    def setUp(self):
        self.long = FilledTradeLevels(
            side="long", filled_at=900, entry_price=100,
            stop_price=98, target_price=106, risk_per_unit=2,
        )
        self.short = FilledTradeLevels(
            side="short", filled_at=900, entry_price=100,
            stop_price=102, target_price=94, risk_per_unit=2,
        )

    def test_long_midpoint_closes_half_and_moves_stop_to_breakeven(self):
        state = initial_trade_management_state(self.long)
        updated, events = process_trade_candle(
            self.long, 101, state, Candle(1800, 100, 101.2, 99.5, 101)
        )
        self.assertEqual([e.reason for e in events], ["crt_midpoint"])
        self.assertEqual(events[0].position_fraction, 0.5)
        self.assertEqual(events[0].price, 101)
        self.assertEqual(updated.remaining_fraction, 0.5)
        self.assertTrue(updated.midpoint_taken)
        self.assertEqual(updated.active_stop, 100)
        self.assertFalse(updated.closed)

    def test_long_remaining_half_exits_at_three_r(self):
        state = initial_trade_management_state(self.long)
        state, _ = process_trade_candle(
            self.long, 101, state, Candle(1800, 100, 101.2, 99.5, 101)
        )
        updated, events = process_trade_candle(
            self.long, 101, state, Candle(2700, 101, 106.1, 100.5, 105)
        )
        self.assertEqual([e.reason for e in events], ["target_3r"])
        self.assertEqual(events[0].position_fraction, 0.5)
        self.assertEqual(events[0].price, 106)
        self.assertTrue(updated.closed)
        self.assertEqual(updated.remaining_fraction, 0)

    def test_breakeven_stop_exits_remaining_half(self):
        state = initial_trade_management_state(self.long)
        state, _ = process_trade_candle(
            self.long, 101, state, Candle(1800, 100, 101.2, 99.5, 101)
        )
        updated, events = process_trade_candle(
            self.long, 101, state, Candle(2700, 101, 102, 99.9, 100.2)
        )
        self.assertEqual([e.reason for e in events], ["breakeven_stop"])
        self.assertEqual(events[0].price, 100)
        self.assertEqual(events[0].position_fraction, 0.5)
        self.assertTrue(updated.closed)

    def test_initial_stop_wins_if_stop_and_target_touched_same_candle(self):
        state = initial_trade_management_state(self.long)
        updated, events = process_trade_candle(
            self.long, 101, state, Candle(1800, 100, 107, 97, 103)
        )
        self.assertEqual([e.reason for e in events], ["stop"])
        self.assertEqual(events[0].position_fraction, 1)
        self.assertEqual(events[0].price, 98)
        self.assertTrue(updated.closed)

    def test_target_before_midpoint_closes_full_position(self):
        state = initial_trade_management_state(self.long)
        updated, events = process_trade_candle(
            self.long, 107, state, Candle(1800, 100, 106.2, 99.5, 105)
        )
        self.assertEqual([e.reason for e in events], ["target_3r"])
        self.assertEqual(events[0].position_fraction, 1)
        self.assertTrue(updated.closed)
        self.assertFalse(updated.midpoint_taken)

    def test_midpoint_and_target_same_candle_process_midpoint_then_target(self):
        state = initial_trade_management_state(self.long)
        updated, events = process_trade_candle(
            self.long, 101, state, Candle(1800, 100, 106.2, 99.5, 105)
        )
        self.assertEqual([e.reason for e in events], ["crt_midpoint", "target_3r"])
        self.assertEqual([e.position_fraction for e in events], [0.5, 0.5])
        self.assertTrue(updated.closed)

    def test_short_midpoint_and_target(self):
        state = initial_trade_management_state(self.short)
        state, events = process_trade_candle(
            self.short, 99, state, Candle(1800, 100, 100.5, 98.8, 99)
        )
        self.assertEqual([e.reason for e in events], ["crt_midpoint"])
        self.assertEqual(state.active_stop, 100)
        self.assertEqual(state.remaining_fraction, 0.5)
        state, events = process_trade_candle(
            self.short, 99, state, Candle(2700, 99, 99.5, 93.9, 94)
        )
        self.assertEqual([e.reason for e in events], ["target_3r"])
        self.assertTrue(state.closed)

    def test_candle_without_exit_level_keeps_position_open(self):
        state = initial_trade_management_state(self.long)
        updated, events = process_trade_candle(
            self.long, 101, state, Candle(1800, 100, 100.5, 99.5, 100.2)
        )
        self.assertEqual(events, ())
        self.assertEqual(updated.remaining_fraction, 1)
        self.assertEqual(updated.active_stop, 98)
        self.assertFalse(updated.midpoint_taken)
        self.assertFalse(updated.closed)
        self.assertEqual(updated.last_processed_time, 1800)

    def test_rejects_non_chronological_candle(self):
        state = initial_trade_management_state(self.long)
        with self.assertRaisesRegex(ValueError, "chronological"):
            process_trade_candle(
                self.long, 101, state, Candle(900, 100, 101, 99, 100)
            )

    def test_closed_trade_cannot_be_processed_again(self):
        state = initial_trade_management_state(self.long)
        state, _ = process_trade_candle(
            self.long, 99, state, Candle(1800, 100, 106.2, 99.5, 105)
        )
        with self.assertRaisesRegex(ValueError, "closed trade"):
            process_trade_candle(
                self.long, 99, state, Candle(2700, 105, 106, 104, 105)
            )


if __name__ == "__main__":
    unittest.main()
