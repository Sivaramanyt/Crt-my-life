import unittest
from unittest.mock import patch

from historical_investigation import (
    build_probe_windows,
    find_missing_timestamps,
    group_timestamps,
    probe_delta_window,
)


def candle(stamp):
    return {"time": stamp}


class HistoricalInvestigationTests(unittest.TestCase):
    def test_finds_exact_missing_timestamps(self):
        docs = [candle(0), candle(1800), candle(2700)]
        self.assertEqual(find_missing_timestamps(docs, 0, 3600, 900), [900])

    def test_ignores_out_of_range_and_misaligned_documents(self):
        docs = [candle(-900), candle(100), candle(0), candle(900)]
        self.assertEqual(find_missing_timestamps(docs, 0, 1800, 900), [])

    def test_groups_adjacent_missing_timestamps(self):
        self.assertEqual(
            group_timestamps([0, 900, 2700], 900),
            [
                {"start": 0, "end": 1800, "missing_candles": 2},
                {"start": 2700, "end": 3600, "missing_candles": 1},
            ],
        )

    def test_xaut_sampling_is_bounded_to_three_windows(self):
        windows = build_probe_windows(
            [{"start": 0, "end": 100 * 86400, "missing_candles": 9600}],
            900, sample_only=True,
        )
        self.assertLessEqual(len(windows), 3)
        self.assertTrue(all(w["end"] - w["start"] <= 14 * 86400 for w in windows))

    @patch("historical_investigation.requests.get")
    def test_probe_returns_exchange_timestamps(self, mock_get):
        response = mock_get.return_value
        response.json.return_value = {
            "success": True,
            "result": [{"time": 900}, {"time": 1800}],
        }
        window = {"start": 900, "end": 2700}
        result = probe_delta_window("XRPUSD", "15m", window, 900)
        self.assertEqual(result["status"], "responded")
        self.assertEqual(result["returned_timestamps"], [900, 1800])

    @patch("historical_investigation.requests.get")
    def test_probe_failure_is_reported_not_raised(self, mock_get):
        mock_get.side_effect = TimeoutError("timeout")
        result = probe_delta_window("XRPUSD", "15m", {"start": 0, "end": 900}, 900)
        self.assertEqual(result["status"], "request_failed")


if __name__ == "__main__":
    unittest.main()
