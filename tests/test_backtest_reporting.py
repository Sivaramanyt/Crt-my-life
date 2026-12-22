import unittest

from backtest_reporting import RealizedTrade, risk_sensitivity, summarize_realized_trades


class BacktestReportingTests(unittest.TestCase):
    def test_metrics_and_compounding_equity(self):
        trades = [
            RealizedTrade("XRPUSD", 100, 3.0),
            RealizedTrade("SUIUSD", 200, -1.0),
            RealizedTrade("XRPUSD", 300, 0.0),
            RealizedTrade("XRPUSD", 400, -1.0),
            RealizedTrade("LINKUSD", 500, -0.5),
        ]
        report = summarize_realized_trades(trades)
        self.assertEqual(report["trade_count"], 5)
        self.assertEqual(report["wins"], 1)
        self.assertEqual(report["losses"], 3)
        self.assertEqual(report["breakevens"], 1)
        self.assertEqual(report["longest_losing_streak"], 2)  # breakeven breaks a losing streak
        self.assertAlmostEqual(report["total_r"], 0.5)
        self.assertEqual(report["equity_curve"][0]["equity"], 1000.0)
        self.assertGreater(report["ending_equity"], 1000.0)
        self.assertIn("XRPUSD", report["per_symbol"])

    def test_risk_sensitivity_uses_three_approved_levels(self):
        reports = risk_sensitivity([RealizedTrade("XRPUSD", 100, 1.0)])
        self.assertEqual(set(reports), {"0.5%", "1.0%", "2.0%"})
        self.assertLess(reports["0.5%"]["ending_equity"], reports["2.0%"]["ending_equity"])

    def test_rejects_gold_and_nonchronological_trades(self):
        with self.assertRaises(ValueError):
            summarize_realized_trades([RealizedTrade("XAUTUSD", 100, 1.0)])
        with self.assertRaises(ValueError):
            summarize_realized_trades([
                RealizedTrade("XRPUSD", 200, 1.0),
                RealizedTrade("XRPUSD", 100, -1.0),
            ])

    def test_empty_report_is_well_defined(self):
        report = summarize_realized_trades([])
        self.assertEqual(report["trade_count"], 0)
        self.assertEqual(report["win_rate_pct"], 0.0)
        self.assertEqual(report["ending_equity"], 1000.0)


if __name__ == "__main__":
    unittest.main()
