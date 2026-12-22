from __future__ import annotations

import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from daily_trade_gate import DailyGlobalTradeGate, trading_day_key

NY = ZoneInfo("America/New_York")


def ts(year, month, day, hour=12, minute=0):
    return int(datetime(year, month, day, hour, minute, tzinfo=NY).timestamp())


class DailyTradeGateTests(unittest.TestCase):
    def test_day_key_uses_new_york_midnight_and_dst(self):
        before = ts(2026, 3, 8, 1, 59)
        after = ts(2026, 3, 8, 3, 0)
        self.assertEqual(trading_day_key(before), "2026-03-08")
        self.assertEqual(trading_day_key(after), "2026-03-08")
        self.assertNotEqual(before, after)

    def test_pending_order_blocks_all_other_setups_globally(self):
        gate = DailyGlobalTradeGate()
        now = ts(2026, 1, 5)
        self.assertTrue(gate.reserve_pending(now))
        self.assertFalse(gate.can_start_setup(now + 900))
        gate.cancel_pending()
        self.assertTrue(gate.can_start_setup(now + 1800))
        self.assertEqual(gate.daily_status(now)["filled_trades"], 0)

    def test_open_trade_blocks_all_other_setups_globally(self):
        gate = DailyGlobalTradeGate()
        now = ts(2026, 1, 5)
        self.assertTrue(gate.reserve_pending(now))
        gate.mark_filled(now + 900)
        self.assertFalse(gate.can_start_setup(now + 1800))
        gate.close_trade("stop")
        self.assertTrue(gate.can_start_setup(now + 2700))

    def test_first_stop_allows_one_more_filled_trade(self):
        gate = DailyGlobalTradeGate()
        now = ts(2026, 1, 5)
        self.assertTrue(gate.reserve_pending(now))
        gate.mark_filled(now + 900)
        gate.close_trade("stop")
        self.assertTrue(gate.reserve_pending(now + 1800))
        gate.mark_filled(now + 2700)
        self.assertFalse(gate.can_start_setup(now + 3600))
        self.assertEqual(gate.daily_status(now)["filled_trades"], 2)
        self.assertEqual(gate.daily_status(now)["stop_losses"], 1)

    def test_second_stop_locks_day(self):
        gate = DailyGlobalTradeGate()
        now = ts(2026, 1, 5)
        for offset in (0, 1800):
            self.assertTrue(gate.reserve_pending(now + offset))
            gate.mark_filled(now + offset + 900)
            gate.close_trade("stop")
        self.assertFalse(gate.can_start_setup(now + 3600))
        self.assertTrue(gate.can_start_setup(ts(2026, 1, 6)))

    def test_win_ends_day(self):
        gate = DailyGlobalTradeGate()
        now = ts(2026, 1, 5)
        self.assertTrue(gate.reserve_pending(now))
        gate.mark_filled(now + 900)
        gate.close_trade("win")
        self.assertFalse(gate.can_start_setup(now + 1800))

    def test_breakeven_ends_day(self):
        gate = DailyGlobalTradeGate()
        now = ts(2026, 1, 5)
        self.assertTrue(gate.reserve_pending(now))
        gate.mark_filled(now + 900)
        gate.close_trade("breakeven")
        self.assertFalse(gate.can_start_setup(now + 1800))

    def test_open_trade_at_midnight_locks_entry_day(self):
        gate = DailyGlobalTradeGate()
        entry = ts(2026, 1, 5, 23, 30)
        next_day = ts(2026, 1, 6, 0, 1)
        self.assertTrue(gate.reserve_pending(entry))
        gate.mark_filled(entry + 60)
        self.assertFalse(gate.can_start_setup(next_day))
        gate.close_trade("stop")
        self.assertFalse(gate.can_start_setup(ts(2026, 1, 5, 23, 59)))
        self.assertTrue(gate.can_start_setup(ts(2026, 1, 6, 0, 2)))

    def test_reject_invalid_outcome_and_missing_pending_or_trade(self):
        gate = DailyGlobalTradeGate()
        with self.assertRaisesRegex(ValueError, "pending"):
            gate.mark_filled(ts(2026, 1, 5))
        with self.assertRaisesRegex(ValueError, "open trade"):
            gate.close_trade("win")
        with self.assertRaisesRegex(ValueError, "outcome"):
            gate.reserve_pending(ts(2026, 1, 5))
            gate.mark_filled(ts(2026, 1, 5) + 900)
            gate.close_trade("unknown")

    def test_invalid_timestamp_rejected(self):
        with self.assertRaises(ValueError):
            trading_day_key(-1)
        with self.assertRaises(ValueError):
            trading_day_key(True)


if __name__ == "__main__":
    unittest.main()
