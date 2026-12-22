from __future__ import annotations

import unittest
from unittest.mock import patch

from backtest_simulator import PendingLimitOrder
from strategy_engine import Candle
import signal_monitor


class SignalMonitorTests(unittest.TestCase):
    def test_splits_segments_at_every_missing_interval(self):
        candles = [
            Candle(0, 10, 11, 9, 10),
            Candle(900, 10, 11, 9, 10),
            Candle(2700, 10, 11, 9, 10),
            Candle(3600, 10, 11, 9, 10),
        ]
        segments = signal_monitor.split_contiguous_segments(candles, 900)
        self.assertEqual([[c.time for c in segment] for segment in segments],
                         [[0, 900], [2700, 3600]])

    def test_long_pending_order_requires_strict_penetration_after_creation(self):
        order = PendingLimitOrder("long", 100.0, 900)
        candles = [
            Candle(900, 100, 101, 99, 100),   # creation candle cannot fill
            Candle(1800, 100, 101, 100, 100), # touch only, not a fill
            Candle(2700, 100, 101, 99.9, 100),
        ]
        self.assertEqual(
            signal_monitor._signal_status(order, candles[1:]),
            ("paper_entry_filled", 2700, 2),
        )

    def test_pending_order_expires_after_twelve_closed_candles(self):
        order = PendingLimitOrder("short", 100.0, 0)
        candles = [Candle(i * 900 + 900, 100, 100, 100, 100) for i in range(12)]
        self.assertEqual(
            signal_monitor._signal_status(order, candles),
            ("expired_unfilled", None, 12),
        )

    def test_pending_order_remains_waiting_before_expiry(self):
        order = PendingLimitOrder("short", 100.0, 0)
        candles = [Candle(i * 900 + 900, 100, 100, 100, 100) for i in range(4)]
        self.assertEqual(
            signal_monitor._signal_status(order, candles),
            ("limit_entry_waiting", None, 4),
        )

    def test_paper_position_exits_at_stop_loss(self):
        candles = [Candle(1800, 100, 101, 98, 99)]
        self.assertEqual(
            signal_monitor._paper_exit("long", 99.0, 103.0, candles),
            ("paper_stop_loss_hit", 1800, 99.0),
        )

    def test_paper_position_exits_at_target(self):
        candles = [Candle(1800, 101, 104, 100, 103)]
        self.assertEqual(
            signal_monitor._paper_exit("long", 99.0, 103.0, candles),
            ("paper_target_hit", 1800, 103.0),
        )

    def test_stop_loss_wins_when_stop_and_target_hit_in_same_candle(self):
        candles = [Candle(1800, 101, 104, 98, 102)]
        self.assertEqual(
            signal_monitor._paper_exit("long", 99.0, 103.0, candles),
            ("paper_stop_loss_hit", 1800, 99.0),
        )

    def test_paper_position_remains_open_when_no_exit_level_is_hit(self):
        candles = [Candle(1800, 101, 102, 100, 101)]
        self.assertEqual(
            signal_monitor._paper_exit("short", 103.0, 97.0, candles),
            ("paper_position_open", None, None),
        )

    def test_fetch_ignores_unclosed_candles_and_invalid_rows(self):
        class Response:
            def raise_for_status(self):
                return None

            def json(self):
                return {
                    "success": True,
                    "result": [
                        {"time": 0, "open": 10, "high": 11, "low": 9, "close": 10, "volume": 1},
                        {"time": 900, "open": 10, "high": 11, "low": 9, "close": 10, "volume": 1},
                        {"time": 1800, "open": 10, "high": 9, "low": 8, "close": 10, "volume": 1},
                    ],
                }

        with patch.object(signal_monitor.requests, "get", return_value=Response()):
            candles, raw_count, warnings = signal_monitor._fetch_closed_candles(
                "XRPUSD", "15m", now=1799
            )
        self.assertEqual(raw_count, 3)
        self.assertEqual([c.time for c in candles], [0])
        self.assertTrue(any("malformed" in warning for warning in warnings))

    def test_groups_related_setups_without_losing_signal_ids(self):
        base = {"symbol": "ADAUSD", "side": "long", "entry_price": 0.1232,
                "stop_loss": 0.1227, "target_3r": 0.1247, "status": "limit_entry_waiting"}
        items = [{**base, "signal_id": "a", "created_at": 1000},
                 {**base, "signal_id": "b", "created_at": 1900},
                 {**base, "signal_id": "c", "created_at": 7000}]
        groups = signal_monitor._group_related_signals(items, window_seconds=3600)
        self.assertEqual(len(groups), 2)
        first = next(group for group in groups if group["grouped_setup_count"] == 2)
        self.assertEqual(first["related_signal_ids"], ["a", "b"])
        self.assertEqual(first["signal_id"], "b")

    def test_scan_only_uses_approved_markets_and_excludes_gold(self):
        with (
            patch.object(signal_monitor, "_fetch_closed_candles", return_value=([], 0, [])),
            patch.object(signal_monitor, "build_multi_timeframe_setups", return_value=()) as build,
        ):
            result = signal_monitor.scan_forward_signals(now=2_000_000_000)
        self.assertEqual(result["markets"], ["XRPUSD", "SUIUSD", "TRXUSD", "ADAUSD", "LINKUSD"])
        self.assertIn("XAUTUSD", result["excluded_markets"])
        self.assertEqual(build.call_count, 5)
        self.assertFalse(result["trading_enabled"])
        self.assertFalse(result["live_order_placement_enabled"])
        self.assertFalse(result["historical_performance_claim_allowed"])


if __name__ == "__main__":
    unittest.main()
