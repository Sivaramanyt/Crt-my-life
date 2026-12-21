import unittest

from historical_validation import analyze_candles


def candle(stamp, open_=10, high=12, low=9, close=11, volume=5):
    return {"time": stamp, "open": open_, "high": high, "low": low, "close": close, "volume": volume}


class HistoricalValidationTests(unittest.TestCase):
    def test_clean_contiguous_series_passes(self):
        result = analyze_candles([candle(0), candle(900)], 900, 0, 1800)
        self.assertTrue(result["ok"])
        self.assertEqual(result["missing_candles"], 0)
        self.assertEqual(result["documents"], 2)

    def test_detects_interior_and_boundary_gaps(self):
        result = analyze_candles([candle(900), candle(2700)], 900, 0, 3600)
        self.assertEqual(result["interior_missing_candles"], 1)
        self.assertEqual(result["leading_missing_candles"], 1)
        self.assertEqual(result["trailing_missing_candles"], 0)
        self.assertEqual(result["missing_candles"], 2)
        self.assertFalse(result["ok"])

    def test_detects_duplicate_timestamps(self):
        result = analyze_candles([candle(0), candle(0)], 900, 0, 900)
        self.assertEqual(result["duplicate_timestamps"], 1)
        self.assertFalse(result["ok"])

    def test_detects_misalignment_and_bad_ohlcv(self):
        result = analyze_candles([candle(10, low=11)], 900)
        self.assertEqual(result["misaligned_timestamps"], 1)
        self.assertEqual(result["invalid_ohlcv"], 1)
        self.assertFalse(result["ok"])

    def test_detects_non_finite_values_and_negative_volume(self):
        result = analyze_candles([candle(0, volume=-1), candle(900, close=float("nan"))], 900)
        self.assertEqual(result["invalid_ohlcv"], 2)
        self.assertFalse(result["ok"])

    def test_detects_non_chronological_input(self):
        result = analyze_candles([candle(900), candle(0)], 900)
        self.assertFalse(result["input_order_chronological"])
        self.assertFalse(result["ok"])

    def test_incomplete_sync_cannot_pass(self):
        result = analyze_candles(
            [candle(0), candle(900)], 900, 0, 1800, sync_status="in_progress"
        )
        self.assertFalse(result["sync_completed"])
        self.assertEqual(result["sync_status"], "in_progress")
        self.assertFalse(result["ok"])

    def test_completed_sync_can_pass(self):
        result = analyze_candles(
            [candle(0), candle(900)], 900, 0, 1800, sync_status="completed"
        )
        self.assertTrue(result["sync_completed"])
        self.assertTrue(result["ok"])


if __name__ == "__main__":
    unittest.main()
