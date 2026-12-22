import unittest
from decimal import Decimal
from unittest.mock import Mock, patch

from delta_product_specs import (
    DeltaProductSpec, ExitFill, approved_slippage_sensitivity,
    fetch_delta_product_snapshot,
    calculate_net_trade_result, calculate_round_trip_fees, size_linear_contracts,
)


def product(**overrides):
    raw = {
        "id": 123,
        "symbol": "XRPUSD",
        "contract_type": "perpetual_futures",
        "notional_type": "vanilla",
        "state": "live",
        "trading_status": "operational",
        "contract_value": "1",
        "contract_unit_currency": "XRP",
        "tick_size": "0.0001",
        "maker_commission_rate": "0.0002",
        "taker_commission_rate": "0.0005",
        "position_size_limit": 100000,
        "underlying_asset": {"symbol": "XRP"},
        "quoting_asset": {"symbol": "USD"},
        "settling_asset": {"symbol": "USD"},
    }
    raw.update(overrides)
    return raw


class DeltaProductSpecTests(unittest.TestCase):
    def test_parse_verified_linear_xrpusd_metadata(self):
        spec = DeltaProductSpec.from_product(product())
        self.assertEqual(spec.symbol, "XRPUSD")
        self.assertEqual(spec.contract_value, Decimal("1"))
        self.assertEqual(spec.taker_commission_rate, Decimal("0.0005"))

    def test_rejects_gold_and_non_candidate_symbols(self):
        with self.assertRaisesRegex(ValueError, "approved"):
            DeltaProductSpec.from_product(product(symbol="XAUTUSD"))

    def test_rejects_inverse_contract(self):
        with self.assertRaisesRegex(ValueError, "vanilla"):
            DeltaProductSpec.from_product(product(notional_type="inverse"))

    def test_rejects_non_usd_quote_or_mismatched_underlying(self):
        with self.assertRaisesRegex(ValueError, "USD-quoted"):
            DeltaProductSpec.from_product(
                product(quoting_asset={"symbol": "INR"})
            )

    def test_rejects_missing_commission_or_contract_metadata(self):
        raw = product()
        raw.pop("taker_commission_rate")
        with self.assertRaisesRegex(ValueError, "taker_commission_rate"):
            DeltaProductSpec.from_product(raw)

    def test_round_trip_fee_includes_gst_and_roles(self):
        spec = DeltaProductSpec.from_product(product())
        fees = calculate_round_trip_fees(
            spec, 10, "1", "1.2", entry_role="maker", exit_role="taker"
        )
        self.assertEqual(fees.entry_notional_usd, Decimal("10"))
        self.assertEqual(fees.exit_notional_usd, Decimal("12"))
        self.assertEqual(fees.entry_fee_usd, Decimal("0.0020"))
        self.assertEqual(fees.exit_fee_usd, Decimal("0.00600"))
        self.assertEqual(fees.gst_usd, Decimal("0.0014400"))
        self.assertEqual(fees.total_fees_usd, Decimal("0.0094400"))

    def test_size_respects_risk_budget_and_includes_fees(self):
        spec = DeltaProductSpec.from_product(product())
        sizing = size_linear_contracts(spec, "1000", "0.01", "1", "0.9")
        self.assertGreater(sizing.contracts, 0)
        self.assertLessEqual(sizing.estimated_total_risk_usd, Decimal("10"))
        self.assertEqual(sizing.capped_by_position_limit, False)

    def test_size_is_zero_if_one_contract_exceeds_risk_budget(self):
        spec = DeltaProductSpec.from_product(product(contract_value="1000"))
        sizing = size_linear_contracts(spec, "1000", "0.01", "1", "0.9")
        self.assertEqual(sizing.contracts, 0)

    def test_position_limit_caps_contract_count(self):
        spec = DeltaProductSpec.from_product(product(position_size_limit=2))
        sizing = size_linear_contracts(spec, "100000", "0.01", "1", "0.9")
        self.assertEqual(sizing.contracts, 2)
        self.assertTrue(sizing.capped_by_position_limit)


    def test_slippage_sensitivity_uses_approved_three_scenarios(self):
        spec = DeltaProductSpec.from_product(product())
        result = approved_slippage_sensitivity(
            spec, "long", 10, "1", "0.9",
            [ExitFill(Decimal("1.1"), Decimal("0.5")),
             ExitFill(Decimal("1.2"), Decimal("0.5"))],
        )
        self.assertEqual(tuple(result), ("0.05%", "0.10%", "0.20%"))
        self.assertGreater(result["0.05%"].net_r, result["0.10%"].net_r)
        self.assertGreater(result["0.10%"].net_r, result["0.20%"].net_r)

    def test_slippage_is_applied_adversely_to_long_and_short_exits(self):
        spec = DeltaProductSpec.from_product(product())
        long_result = calculate_net_trade_result(
            spec, "long", 1, "1", "0.9",
            [ExitFill(Decimal("1.1"), Decimal("1"))], "0.01",
        )
        short_result = calculate_net_trade_result(
            spec, "short", 1, "1", "1.1",
            [ExitFill(Decimal("0.9"), Decimal("1"))], "0.01",
        )
        self.assertLess(long_result.gross_pnl_usd, Decimal("0.1"))
        self.assertLess(short_result.gross_pnl_usd, Decimal("0.1"))

    def test_exit_fractions_must_close_full_position(self):
        spec = DeltaProductSpec.from_product(product())
        with self.assertRaisesRegex(ValueError, "sum exactly to one"):
            calculate_net_trade_result(
                spec, "long", 1, "1", "0.9",
                [ExitFill(Decimal("1.1"), Decimal("0.5"))], "0.001",
            )

    def test_invalid_slippage_rejected(self):
        spec = DeltaProductSpec.from_product(product())
        with self.assertRaisesRegex(ValueError, "slippage_fraction"):
            calculate_net_trade_result(
                spec, "long", 1, "1", "0.9",
                [ExitFill(Decimal("1.1"), Decimal("1"))], "1.0",
            )


    @patch("delta_product_specs.requests.get")
    def test_fetches_public_read_only_product_snapshot(self, get):
        response = Mock()
        response.json.return_value = {"success": True, "result": [product()]}
        response.raise_for_status.return_value = None
        get.return_value = response
        snapshot = fetch_delta_product_snapshot()
        self.assertIn("XRPUSD", snapshot.specs)
        self.assertEqual(snapshot.specs["XRPUSD"].contract_value, Decimal("1"))
        self.assertIn("SUIUSD", snapshot.missing_symbols)
        self.assertTrue(snapshot.retrieved_at_utc.endswith("+00:00"))
        get.assert_called_once()
        self.assertEqual(get.call_args.kwargs["timeout"], 10.0)

    @patch("delta_product_specs.requests.get")
    def test_rejects_unsuccessful_product_api_response(self, get):
        response = Mock()
        response.json.return_value = {"success": False, "result": []}
        response.raise_for_status.return_value = None
        get.return_value = response
        with self.assertRaisesRegex(ValueError, "unsuccessful"):
            fetch_delta_product_snapshot()


    def test_non_usd_settlement_metadata_is_visible_but_usd_pnl_is_blocked(self):
        spec = DeltaProductSpec.from_product(
            product(settling_asset={"symbol": "INR"})
        )
        self.assertFalse(spec.usd_cost_model_supported)
        with self.assertRaisesRegex(ValueError, "explicit FX conversion"):
            size_linear_contracts(spec, "1000", "0.01", "1", "0.9")
        with self.assertRaisesRegex(ValueError, "explicit FX conversion"):
            calculate_round_trip_fees(spec, 1, "1", "1.1")


    def test_missing_settlement_metadata_is_preserved_as_unsupported(self):
        raw = product()
        raw.pop("settling_asset")
        spec = DeltaProductSpec.from_product(raw)
        self.assertEqual(spec.settling_asset, "UNKNOWN")
        self.assertFalse(spec.usd_cost_model_supported)
        with self.assertRaisesRegex(ValueError, "explicit FX conversion"):
            size_linear_contracts(spec, "1000", "0.01", "1", "0.9")


if __name__ == "__main__":
    unittest.main()
