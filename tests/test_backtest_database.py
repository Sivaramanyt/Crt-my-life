import unittest

from backtest_database import load_market_inputs
from strategy_engine import SYMBOLS


class FakeCursor(list):
    def sort(self, field, direction):
        return self
    def batch_size(self, size):
        return self


class FakeCollection:
    def __init__(self):
        self.queries = []
    def find_one(self, query):
        return {
            "requested_start": 0,
            "requested_end": 14400 if query["_id"].endswith(":4h") else 900,
        }
    def find(self, query, projection):
        self.queries.append(query)
        return FakeCursor([{
            "time": 0, "open": 1, "high": 2, "low": 0.5,
            "close": 1.5, "volume": 10,
        }])


class FakeDatabase:
    def __init__(self):
        self.collections = {
            "candles": FakeCollection(),
            "historical_sync": FakeCollection(),
        }
    def __getitem__(self, name):
        return self.collections[name]


class BacktestDatabaseTests(unittest.TestCase):
    def test_loads_only_approved_markets_and_both_timeframes(self):
        db = FakeDatabase()
        inputs = load_market_inputs(db)
        self.assertEqual(tuple(item.symbol for item in inputs), SYMBOLS)
        self.assertNotIn("XAUTUSD", [item.symbol for item in inputs])
        self.assertEqual(len(db["candles"].queries), len(SYMBOLS) * 2)
        self.assertEqual(inputs[0].four_hour_expected_start, 0)
        self.assertEqual(inputs[0].fifteen_minute_expected_end, 900)


if __name__ == "__main__":
    unittest.main()
