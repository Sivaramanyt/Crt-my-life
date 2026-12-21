import unittest

from historical_gap_repair import candles_to_recover


class HistoricalGapRecoveryTests(unittest.TestCase):
    def test_only_expected_valid_closed_timestamps_are_kept(self):
        rows = [
            {"time": 900, "open": 10, "high": 12, "low": 9, "close": 11, "volume": 5},
            {"time": 1800, "open": 11, "high": 13, "low": 10, "close": 12, "volume": 5},
            {"time": 2700, "open": 12, "high": 14, "low": 11, "close": 13, "volume": 5},
            {"time": 3600, "open": 13, "high": 12, "low": 11, "close": 12, "volume": 5},
        ]
        result = candles_to_recover(rows, "XRPUSD", "15m", {900, 1800}, now=100_000)
        self.assertEqual([row["time"] for row in result], [900, 1800])

    def test_unclosed_candle_is_not_recovered(self):
        rows = [
            {"time": 99_900, "open": 10, "high": 12, "low": 9, "close": 11, "volume": 5},
        ]
        result = candles_to_recover(rows, "XRPUSD", "15m", {99_900}, now=100_000)
        self.assertEqual(result, [])

    def test_invalid_ohlcv_is_not_recovered(self):
        rows = [
            {"time": 900, "open": 10, "high": 8, "low": 9, "close": 11, "volume": 5},
        ]
        result = candles_to_recover(rows, "XRPUSD", "15m", {900}, now=100_000)
        self.assertEqual(result, [])


if __name__ == "__main__":
    unittest.main()
