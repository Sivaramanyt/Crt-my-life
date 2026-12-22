from __future__ import annotations

import unittest
from types import SimpleNamespace

from backtest_portfolio_replay import (
    PortfolioSetup, run_portfolio_replay, run_portfolio_slippage_sensitivity,
    run_portfolio_parameter_sensitivity,
)
from delta_product_specs import DeltaProductSpec
from backtest_simulator import PendingLimitOrder
from strategy_engine import Candle


def _candidate(symbol="XRPUSD", created_at=1800, side="long", source_order=0,
               candles=None, midpoint=101.0):
    model1 = (
        Candle(0, 100, 101, 98, 99)
        if side == "long"
        else Candle(0, 100, 102, 99, 101)
    )
    order = PendingLimitOrder(side, 100, created_at)
    model1_event = SimpleNamespace(side=side, model1_candle=model1)
    cisd_event = SimpleNamespace(cisd_time=created_at)
    setup = SimpleNamespace(
        symbol=symbol, pending_order=order,
        model1_event=model1_event, cisd_event=cisd_event,
    )
    if candles is None:
        candles = [
            model1,
            Candle(900, 99, 100, 98, 99),
            Candle(1800, 100, 101, 99, 100),
            Candle(2700, 100, 102, 99.5, 101.5),  # strict long fill
            Candle(3600, 101.5, 102, 101, 101.5), # midpoint
            Candle(4500, 101, 101.5, 99.5, 100),  # breakeven stop
        ]
    return PortfolioSetup(setup, candles, midpoint, source_order)


class PortfolioReplayTests(unittest.TestCase):
    def test_fills_then_takes_midpoint_and_breakeven(self):
        result = run_portfolio_replay([_candidate()])
        self.assertEqual(len(result.trades), 1)
        trade = result.trades[0]
        self.assertEqual(trade.filled_at, 2700)
        self.assertEqual([event.reason for event in trade.exit_events],
                         ["crt_midpoint", "breakeven_stop"])
        self.assertEqual(trade.outcome, "win")
        self.assertIsNone(result.open_trade)
        self.assertFalse(result.trading_enabled)

    def test_order_creation_candle_cannot_fill_and_expiry_is_12_bars(self):
        model1 = _candidate().setup.model1_event.model1_candle
        bars = [model1] + [
            Candle(i * 900, 100, 101, 100, 100)
            for i in range(1, 15)
        ]
        # The order is created at bar 2; all 12 subsequent bars only touch 100.
        item = _candidate(candles=bars)
        result = run_portfolio_replay([item])
        self.assertEqual(result.trades, ())
        self.assertEqual(result.expired_orders, 1)
        self.assertEqual(result.unfilled_orders, 0)

    def test_rejects_gap_in_candidate_segment(self):
        item = _candidate(candles=[
            Candle(0, 100, 101, 98, 99),
            Candle(900, 99, 100, 98, 99),
            Candle(1800, 100, 101, 99, 100),
            Candle(3600, 100, 102, 99, 101),
        ])
        with self.assertRaisesRegex(ValueError, "contiguous"):
            run_portfolio_replay([item])

    def test_candidate_while_first_position_is_open_is_rejected(self):
        first = _candidate(source_order=0)
        second = _candidate(symbol="SUIUSD", created_at=3600, source_order=1)
        result = run_portfolio_replay([first, second])
        self.assertEqual(len(result.trades), 1)
        self.assertEqual(len(result.rejected_setups), 1)
        self.assertEqual(
            result.rejected_setups[0]["reason"],
            "global_pending_or_open_slot_busy",
        )

    def test_xaut_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "approved"):
            run_portfolio_replay([_candidate(symbol="XAUTUSD")])


    def test_costed_replay_sizes_contracts_and_records_net_costs(self):
        raw = {
            "id": 1, "symbol": "XRPUSD", "contract_type": "perpetual_futures",
            "notional_type": "vanilla", "state": "live", "trading_status": "operational",
            "contract_value": "1", "contract_unit_currency": "XRP",
            "tick_size": "0.01", "maker_commission_rate": "0.0002",
            "taker_commission_rate": "0.0005", "position_size_limit": 100000,
            "underlying_asset": {"symbol": "XRP"}, "quoting_asset": {"symbol": "USD"},
            "settling_asset": {"symbol": "USD"},
        }
        spec = DeltaProductSpec.from_product(raw)
        result = run_portfolio_replay([_candidate()], {"XRPUSD": spec},
                                      slippage_fraction="0.0005")
        self.assertEqual(len(result.trades), 1)
        trade = result.trades[0]
        self.assertGreater(trade.contracts, 0)
        self.assertIsNotNone(trade.net_r)
        self.assertGreater(trade.fees_usd, 0)
        self.assertEqual(trade.slippage_fraction, 0.0005)
        self.assertEqual(result.mode, "offline-costed-net-R")
        self.assertAlmostEqual(result.ending_equity_usd, 1000.0 + trade.net_pnl_usd)

    def test_costed_replay_rejects_zero_contract_size(self):
        raw = {
            "id": 1, "symbol": "XRPUSD", "contract_type": "perpetual_futures",
            "notional_type": "vanilla", "state": "live", "trading_status": "operational",
            "contract_value": "1000", "contract_unit_currency": "XRP",
            "tick_size": "0.01", "maker_commission_rate": "0.0002",
            "taker_commission_rate": "0.0005", "position_size_limit": 100000,
            "underlying_asset": {"symbol": "XRP"}, "quoting_asset": {"symbol": "USD"},
            "settling_asset": {"symbol": "USD"},
        }
        spec = DeltaProductSpec.from_product(raw)
        result = run_portfolio_replay([_candidate()], {"XRPUSD": spec})
        self.assertEqual(result.trades, ())
        self.assertEqual(result.rejected_setups[0]["reason"],
                         "risk_budget_below_minimum_contract")

    def test_costed_replay_requires_verified_spec_for_candidate(self):
        result = run_portfolio_replay([_candidate()], {})
        self.assertEqual(result.trades, ())
        self.assertEqual(result.rejected_setups[0]["reason"],
                         "missing_verified_product_spec")

    def test_portfolio_slippage_sensitivity_runs_all_three_cases(self):
        raw = {
            "id": 1, "symbol": "XRPUSD", "contract_type": "perpetual_futures",
            "notional_type": "vanilla", "state": "live", "trading_status": "operational",
            "contract_value": "1", "contract_unit_currency": "XRP",
            "tick_size": "0.01", "maker_commission_rate": "0.0002",
            "taker_commission_rate": "0.0005", "position_size_limit": 100000,
            "underlying_asset": {"symbol": "XRP"}, "quoting_asset": {"symbol": "USD"},
            "settling_asset": {"symbol": "USD"},
        }
        spec = DeltaProductSpec.from_product(raw)
        results = run_portfolio_slippage_sensitivity([_candidate()], {"XRPUSD": spec})
        self.assertEqual(tuple(results), ("0.05%", "0.10%", "0.20%"))
        nets = [results[key].trades[0].net_r for key in results]
        self.assertGreater(nets[0], nets[1])
        self.assertGreater(nets[1], nets[2])


    def test_daily_gate_uses_net_outcome_after_fees(self):
        raw = {
            "id": 1, "symbol": "XRPUSD", "contract_type": "perpetual_futures",
            "notional_type": "vanilla", "state": "live", "trading_status": "operational",
            "contract_value": "1", "contract_unit_currency": "XRP",
            "tick_size": "0.01", "maker_commission_rate": "0.05",
            "taker_commission_rate": "0.05", "position_size_limit": 100000,
            "underlying_asset": {"symbol": "XRP"}, "quoting_asset": {"symbol": "USD"},
            "settling_asset": {"symbol": "USD"},
        }
        spec = DeltaProductSpec.from_product(raw)
        result = run_portfolio_replay(
            [_candidate()], {"XRPUSD": spec}, starting_equity_usd="10000"
        )
        self.assertEqual(len(result.trades), 1)
        self.assertGreater(result.trades[0].gross_r, 0)
        self.assertLess(result.trades[0].net_r, 0)
        self.assertEqual(result.trades[0].outcome, "stop")


    def test_full_parameter_sensitivity_runs_nine_cases(self):
        raw = {
            "id": 1, "symbol": "XRPUSD", "contract_type": "perpetual_futures",
            "notional_type": "vanilla", "state": "live", "trading_status": "operational",
            "contract_value": "1", "contract_unit_currency": "XRP",
            "tick_size": "0.01", "maker_commission_rate": "0.0002",
            "taker_commission_rate": "0.0005", "position_size_limit": 100000,
            "underlying_asset": {"symbol": "XRP"}, "quoting_asset": {"symbol": "USD"},
            "settling_asset": {"symbol": "USD"},
        }
        spec = DeltaProductSpec.from_product(raw)
        results = run_portfolio_parameter_sensitivity([_candidate()], {"XRPUSD": spec})
        self.assertEqual(len(results), 9)
        self.assertIn("0.05% / 0.5% risk", results)
        self.assertIn("0.20% / 2.0% risk", results)


if __name__ == "__main__":
    unittest.main()
