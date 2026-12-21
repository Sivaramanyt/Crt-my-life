import unittest

from historical_data import iter_time_windows, parse_candles


class HistoricalDataTests(unittest.TestCase):
    def test_time_windows_cover_range_without_overlap(self):
        self.assertEqual(
            list(iter_time_windows(0, 10, 4)),
            [(0, 4), (4, 8), (8, 10)],
        )

    def test_parser_keeps_closed_valid_candles_and_deduplicates(self):
        row = {
            "time": 100, "open": 10, "high": 12,
            "low": 9, "close": 11, "volume": 5,
        }
        parsed, invalid = parse_candles(
            [row, dict(row), {
                "time": 200, "open": 11, "high": 13,
                "low": 10, "close": 12, "volume": 4,
            }],
            "XRPUSD", "15m", 1000,
        )
        self.assertEqual(invalid, 0)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["time"], 100)
        self.assertEqual(parsed[0]["symbol"], "XRPUSD")
        self.assertEqual(parsed[0]["resolution"], "15m")

    def test_parser_rejects_invalid_ohlcv(self):
        parsed, invalid = parse_candles(
            [{"time": 100, "open": 10, "high": 8,
              "low": 9, "close": 11, "volume": 5}],
            "XRPUSD", "15m", 2000,
        )
        self.assertEqual(parsed, [])
        self.assertEqual(invalid, 1)


if __name__ == "__main__":
    unittest.main()
