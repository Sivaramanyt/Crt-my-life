import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

import main


class DeltaProductEndpointTests(unittest.TestCase):
    @patch("main.fetch_delta_product_snapshot")
    def test_endpoint_returns_read_only_decimal_string_specs(self, fetch):
        spec = SimpleNamespace(
            product_id=12, contract_type="perpetual_futures",
            notional_type="vanilla", contract_value=Decimal("1"),
            contract_unit_currency="XRP", tick_size=Decimal("0.0001"),
            maker_commission_rate=Decimal("0.0002"),
            taker_commission_rate=Decimal("0.0005"),
            position_size_limit=10000, quoting_asset="USD",
            underlying_asset="XRP", settling_asset="USD", usd_cost_model_supported=True,
        )
        fetch.return_value = SimpleNamespace(
            retrieved_at_utc="2026-12-22T00:00:00+00:00",
            source_url="https://api.india.delta.exchange/v2/products",
            specs={"XRPUSD": spec}, missing_symbols=("SUIUSD",),
        )
        result = main.get_backtest_delta_product_specs()
        self.assertFalse(result["trading_enabled"])
        self.assertEqual(result["specs"]["XRPUSD"]["contract_value"], "1")
        self.assertEqual(result["missing_symbols"], ["SUIUSD"])

    @patch("main.fetch_delta_product_snapshot", side_effect=RuntimeError("offline"))
    def test_endpoint_returns_503_when_product_data_unavailable(self, fetch):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as raised:
            main.get_backtest_delta_product_specs()
        self.assertEqual(raised.exception.status_code, 503)


if __name__ == "__main__":
    unittest.main()
