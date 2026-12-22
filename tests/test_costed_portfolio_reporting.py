import unittest
from types import SimpleNamespace

from backtest_reporting import summarize_costed_portfolio_trades


class CostedPortfolioReportingTests(unittest.TestCase):
    def test_reports_actual_usd_pnl_drawdown_and_market_breakdown(self):
        trades = [
            SimpleNamespace(symbol="XRPUSD", closed_at=100, net_r=1.0,
                            net_pnl_usd=10.0, fees_usd=1.0),
            SimpleNamespace(symbol="SUIUSD", closed_at=200, net_r=-0.5,
                            net_pnl_usd=-5.0, fees_usd=0.8),
            SimpleNamespace(symbol="XRPUSD", closed_at=300, net_r=0.5,
                            net_pnl_usd=5.0, fees_usd=0.6),
        ]
        report = summarize_costed_portfolio_trades(trades)
        self.assertEqual(report["trade_count"], 3)
        self.assertEqual(report["wins"], 2)
        self.assertEqual(report["losses"], 1)
        self.assertAlmostEqual(report["total_net_pnl_usd"], 10.0)
        self.assertAlmostEqual(report["total_fees_usd"], 2.4)
        self.assertAlmostEqual(report["ending_equity_usd"], 1010.0)
        self.assertAlmostEqual(report["max_drawdown_usd"], 5.0)
        self.assertAlmostEqual(report["max_drawdown_pct"], 5.0 / 1010.0 * 100.0)
        self.assertEqual(report["longest_losing_streak"], 1)
        self.assertEqual(report["per_symbol"]["XRPUSD"]["trades"], 2)

    def test_rejects_gross_only_trade_without_net_cost_fields(self):
        trade = SimpleNamespace(
            symbol="XRPUSD", closed_at=100, net_r=None,
            net_pnl_usd=None, fees_usd=None,
        )
        with self.assertRaisesRegex(ValueError, "net_r"):
            summarize_costed_portfolio_trades([trade])

    def test_rejects_unapproved_symbol(self):
        trade = SimpleNamespace(
            symbol="XAUTUSD", closed_at=100, net_r=1,
            net_pnl_usd=10, fees_usd=1,
        )
        with self.assertRaisesRegex(ValueError, "approved"):
            summarize_costed_portfolio_trades([trade])


if __name__ == "__main__":
    unittest.main()
