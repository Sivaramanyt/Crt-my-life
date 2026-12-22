import unittest
from types import SimpleNamespace
from unittest.mock import patch

from backtest_orchestrator import (
    MarketReplayInput, run_historical_portfolio_replay,
)
from backtest_simulator import PendingLimitOrder
from delta_product_specs import DeltaProductSpec
from strategy_engine import Candle, SYMBOLS


def docs(times, model1=False):
    rows = []
    for stamp in times:
        if model1 and stamp == times[0]:
            rows.append({
                "time": stamp, "open": 100, "high": 101,
                "low": 98, "close": 99, "volume": 1,
            })
        else:
            rows.append({
                "time": stamp, "open": 100, "high": 102,
                "low": 99, "close": 101, "volume": 1,
            })
    return rows


class HistoricalPortfolioOrchestratorTests(unittest.TestCase):
    def test_gap_diagnostics_and_empty_setup_replay(self):
        market = MarketReplayInput(
            symbol="XRPUSD",
            four_hour_documents=docs([0, 14400]),
            fifteen_minute_documents=docs([0, 900, 1800, 3600]),
            four_hour_expected_start=0, four_hour_expected_end=28800,
            fifteen_minute_expected_start=0, fifteen_minute_expected_end=4500,
        )
        with patch("backtest_orchestrator.run_gap_safe_strategy_replay") as run:
            run.return_value = SimpleNamespace(setups=(), setup_count=0)
            result = run_historical_portfolio_replay([market])
        self.assertFalse(result.full_history_complete)
        self.assertEqual(result.diagnostics[0].fifteen_minute["missing_candles"], 1)
        self.assertEqual(result.portfolio.trades, ())
        self.assertFalse(result.trading_enabled)

    def test_links_detected_setup_to_its_exact_gap_bounded_segment(self):
        bars = [
            {"time": 14400, "open": 100, "high": 101, "low": 98, "close": 99, "volume": 1},
            {"time": 15300, "open": 99, "high": 100, "low": 98, "close": 99, "volume": 1},
            {"time": 16200, "open": 100, "high": 101, "low": 99, "close": 100, "volume": 1},
            {"time": 17100, "open": 100, "high": 102, "low": 99.5, "close": 101.5, "volume": 1},
            {"time": 18000, "open": 101.5, "high": 102, "low": 101, "close": 101.5, "volume": 1},
            {"time": 18900, "open": 101, "high": 101.5, "low": 99.5, "close": 100, "volume": 1},
        ]
        model1 = Candle(14400, 100, 101, 98, 99, 1)
        setup = SimpleNamespace(
            symbol="XRPUSD",
            pending_order=PendingLimitOrder("long", 100, 16200),
            model1_event=SimpleNamespace(side="long", model1_candle=model1),
            cisd_event=SimpleNamespace(cisd_time=16200),
        )
        linked = SimpleNamespace(
            setup=setup, fifteen_minute_segment_index=0,
            crt_context=SimpleNamespace(crt_time=0, midpoint=101.0),
        )
        market = MarketReplayInput(
            symbol="XRPUSD",
            four_hour_documents=docs([0, 14400]),
            fifteen_minute_documents=bars,
            four_hour_expected_start=0, four_hour_expected_end=28800,
            fifteen_minute_expected_start=14400, fifteen_minute_expected_end=19800,
        )
        with patch("backtest_orchestrator.run_gap_safe_strategy_replay") as run:
            run.return_value = SimpleNamespace(setups=(linked,), setup_count=1)
            result = run_historical_portfolio_replay([market])
        self.assertTrue(result.full_history_complete)
        self.assertEqual(len(result.portfolio.trades), 1)
        self.assertEqual(result.portfolio.trades[0].filled_at, 17100)

    def test_rejects_gold_and_duplicate_markets(self):
        gold = MarketReplayInput("XAUTUSD", [], [])
        with self.assertRaisesRegex(ValueError, "approved"):
            run_historical_portfolio_replay([gold])
        market = MarketReplayInput("XRPUSD", [], [])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            run_historical_portfolio_replay([market, market])


    def test_non_usd_settlement_blocks_costed_sensitivity(self):
        markets = [MarketReplayInput(symbol, [], []) for symbol in SYMBOLS]
        specs = {}
        for index, symbol in enumerate(SYMBOLS, start=1):
            underlying = symbol[:-3]
            specs[symbol] = DeltaProductSpec.from_product({
                "id": index, "symbol": symbol,
                "contract_type": "perpetual_futures", "notional_type": "vanilla",
                "state": "live", "trading_status": "operational",
                "contract_value": "1", "contract_unit_currency": underlying,
                "tick_size": "0.01", "maker_commission_rate": "0.0002",
                "taker_commission_rate": "0.0005", "position_size_limit": 1000,
                "underlying_asset": {"symbol": underlying},
                "quoting_asset": {"symbol": "USD"},
                "settling_asset": {"symbol": "INR"},
            })
        with patch("backtest_orchestrator.run_gap_safe_strategy_replay") as run:
            run.return_value = SimpleNamespace(setups=(), setup_count=0)
            result = run_historical_portfolio_replay(markets, product_specs=specs)
        self.assertIsNone(result.costed_scenarios)
        self.assertEqual(result.unsupported_product_specs, SYMBOLS)


if __name__ == "__main__":
    unittest.main()
