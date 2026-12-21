import unittest

from backtest_engine import analyze_candle_series


def candle(stamp, open_=10, high=12, low=9, close=11, volume=5):
    return {
        "symbol": "XRPUSD", "resolution": "15m", "time": stamp,
        "open": open_, "high": high, "low": low, "close": close, "volume": volume,
    }


class BacktestReadinessTests(unittest.TestCase):
    def test_complete_series_is_ready(self):
        report = analyze_candle_series(
            [candle(0), candle(900), candle(1800)], 900, 0, 2700
        )
        self.assertTrue(report["ready"])
        self.assertEqual(report["missing_candles"], 0)
        self.assertEqual(report["expected_candles"], 3)

    def test_interior_gap_is_reported_without_fabricating_candles(self):
        report = analyze_candle_series(
            [candle(0), candle(1800)], 900, 0, 2700
        )
        self.assertFalse(report["ready"])
        self.assertEqual(report["missing_candles"], 1)
        self.assertEqual(
            report["missing_ranges"],
            [{"start": 900, "end": 1800, "missing_candles": 1}],
        )

    def test_leading_and_trailing_gaps_are_reported(self):
        report = analyze_candle_series(
            [candle(900)], 900, 0, 2700
        )
        self.assertEqual(report["leading_missing_candles"], 1)
        self.assertEqual(report["trailing_missing_candles"], 1)
        self.assertEqual(report["missing_candles"], 2)

    def test_invalid_ohlcv_is_rejected(self):
        report = analyze_candle_series(
            [candle(0, high=8)], 900, 0, 900
        )
        self.assertFalse(report["ready"])
        self.assertEqual(report["invalid_ohlcv"], 1)

    def test_duplicate_and_misaligned_timestamps_are_rejected(self):
        report = analyze_candle_series(
            [candle(0), candle(0), candle(901)], 900, 0, 1800
        )
        self.assertFalse(report["ready"])
        self.assertEqual(report["duplicate_timestamps"], 1)
        self.assertEqual(report["misaligned_timestamps"], 1)


if __name__ == "__main__":
    unittest.main()
