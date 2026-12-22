"""Strict Delta Exchange India perpetual-product metadata and cost math.

This module accepts a captured public /v2/products response. It does not
fetch data, authenticate, place orders, or assume that another symbol shares
XRPUSD's contract multiplier. Only vanilla USD-quoted linear perpetuals whose
underlying matches the approved symbol are accepted.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_FLOOR
from typing import Any, Mapping

import requests

from strategy_engine import SYMBOLS

GST_RATE = Decimal("0.18")
DELTA_INDIA_PRODUCTS_URL = "https://api.india.delta.exchange/v2/products"


def _decimal(value: Any, field: str) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{field} is required as a decimal value")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError(f"{field} must be a valid decimal") from None
    if not result.is_finite():
        raise ValueError(f"{field} must be finite")
    return result


@dataclass(frozen=True)
class DeltaProductSpec:
    symbol: str
    product_id: int
    contract_value: Decimal
    contract_unit_currency: str
    tick_size: Decimal
    maker_commission_rate: Decimal
    taker_commission_rate: Decimal
    position_size_limit: int
    state: str
    trading_status: str
    contract_type: str
    notional_type: str
    quoting_asset: str
    underlying_asset: str
    settling_asset: str
    source_url: str = DELTA_INDIA_PRODUCTS_URL

    @property
    def usd_cost_model_supported(self) -> bool:
        """USD P&L is safe only when the product settles in USD."""
        return self.settling_asset == "USD" and self.contract_unit_currency == self.underlying_asset

    @classmethod
    def from_product(cls, raw: Mapping[str, Any]) -> "DeltaProductSpec":
        if not isinstance(raw, Mapping):
            raise ValueError("product must be an object")
        symbol = raw.get("symbol")
        if symbol not in SYMBOLS:
            raise ValueError("product is not an approved trading candidate")
        if raw.get("contract_type") != "perpetual_futures":
            raise ValueError("only perpetual futures products are supported")
        if raw.get("notional_type") != "vanilla":
            raise ValueError("only vanilla linear contracts are supported")
        if raw.get("state") != "live" or raw.get("trading_status") != "operational":
            raise ValueError("product must be live and operational")

        def asset_symbol(key: str, required: bool = True) -> str:
            asset = raw.get(key)
            if not isinstance(asset, Mapping) or not isinstance(asset.get("symbol"), str):
                if required:
                    raise ValueError(f"{key}.symbol is required")
                return "UNKNOWN"
            return asset["symbol"]

        underlying = asset_symbol("underlying_asset")
        quoting = asset_symbol("quoting_asset")
        settling = asset_symbol("settling_asset", required=False)
        if underlying != symbol[:-3] or quoting != "USD":
            raise ValueError("product must be USD-quoted with a matching underlying")
        contract_unit = raw.get("contract_unit_currency")
        if not isinstance(contract_unit, str) or not contract_unit:
            contract_unit = "UNKNOWN"

        product_id = raw.get("id")
        if isinstance(product_id, bool) or not isinstance(product_id, int) or product_id <= 0:
            raise ValueError("product id must be a positive integer")
        limit = raw.get("position_size_limit")
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            raise ValueError("position_size_limit must be a positive integer")

        values = {
            "contract_value": _decimal(raw.get("contract_value"), "contract_value"),
            "tick_size": _decimal(raw.get("tick_size"), "tick_size"),
            "maker_commission_rate": _decimal(raw.get("maker_commission_rate"), "maker_commission_rate"),
            "taker_commission_rate": _decimal(raw.get("taker_commission_rate"), "taker_commission_rate"),
        }
        if values["contract_value"] <= 0 or values["tick_size"] <= 0:
            raise ValueError("contract_value and tick_size must be positive")
        if values["maker_commission_rate"] < 0 or values["taker_commission_rate"] < 0:
            raise ValueError("commission rates cannot be negative")
        return cls(
            symbol=symbol, product_id=product_id,
            contract_value=values["contract_value"],
            contract_unit_currency=contract_unit,
            tick_size=values["tick_size"],
            maker_commission_rate=values["maker_commission_rate"],
            taker_commission_rate=values["taker_commission_rate"],
            position_size_limit=limit,
            state="live", trading_status="operational",
            contract_type="perpetual_futures", notional_type="vanilla",
            quoting_asset=quoting, underlying_asset=underlying,
            settling_asset=settling,
        )


@dataclass(frozen=True)
class ContractSizing:
    contracts: int
    risk_budget_usd: Decimal
    estimated_stop_loss_usd: Decimal
    estimated_entry_fee_usd: Decimal
    estimated_exit_fee_usd: Decimal
    estimated_total_risk_usd: Decimal
    capped_by_position_limit: bool


@dataclass(frozen=True)
class RoundTripFees:
    entry_notional_usd: Decimal
    exit_notional_usd: Decimal
    entry_fee_usd: Decimal
    exit_fee_usd: Decimal
    gst_usd: Decimal
    total_fees_usd: Decimal


def _require_usd_settlement(spec: DeltaProductSpec) -> None:
    if not spec.usd_cost_model_supported:
        raise ValueError(
            f"{spec.symbol} settles in {spec.settling_asset}; USD cost/PnL requires an explicit FX conversion model"
        )


def calculate_round_trip_fees(
    spec: DeltaProductSpec,
    contracts: int,
    entry_price: Decimal | str | float,
    exit_price: Decimal | str | float,
    entry_role: str = "taker",
    exit_role: str = "taker",
) -> RoundTripFees:
    _require_usd_settlement(spec)
    if isinstance(contracts, bool) or not isinstance(contracts, int) or contracts <= 0:
        raise ValueError("contracts must be a positive integer")
    entry = _decimal(entry_price, "entry_price")
    exit_ = _decimal(exit_price, "exit_price")
    if entry <= 0 or exit_ <= 0:
        raise ValueError("prices must be positive")
    rates = {"maker": spec.maker_commission_rate, "taker": spec.taker_commission_rate}
    if entry_role not in rates or exit_role not in rates:
        raise ValueError("execution roles must be maker or taker")
    multiplier = spec.contract_value * contracts
    entry_notional = entry * multiplier
    exit_notional = exit_ * multiplier
    entry_fee = entry_notional * rates[entry_role]
    exit_fee = exit_notional * rates[exit_role]
    gst = (entry_fee + exit_fee) * GST_RATE
    return RoundTripFees(
        entry_notional_usd=entry_notional, exit_notional_usd=exit_notional,
        entry_fee_usd=entry_fee, exit_fee_usd=exit_fee, gst_usd=gst,
        total_fees_usd=entry_fee + exit_fee + gst,
    )


def size_linear_contracts(
    spec: DeltaProductSpec,
    equity_usd: Decimal | str | float,
    risk_fraction: Decimal | str | float,
    entry_price: Decimal | str | float,
    stop_price: Decimal | str | float,
    fee_role: str = "taker",
    slippage_fraction: Decimal | str | float = Decimal("0"),
) -> ContractSizing:
    """Floor to whole contracts using stop loss plus conservative round-trip fees.

    Fee role defaults to taker on both legs because candle data cannot prove
    maker execution. No leverage or margin assumption is included.
    """
    _require_usd_settlement(spec)
    equity = _decimal(equity_usd, "equity_usd")
    risk = _decimal(risk_fraction, "risk_fraction")
    entry = _decimal(entry_price, "entry_price")
    stop = _decimal(stop_price, "stop_price")
    if equity <= 0 or not Decimal("0") < risk <= Decimal("1"):
        raise ValueError("equity must be positive and risk_fraction in (0, 1]")
    if entry <= 0 or stop <= 0 or entry == stop:
        raise ValueError("entry and stop must be positive and different")
    if fee_role not in ("maker", "taker"):
        raise ValueError("fee_role must be maker or taker")
    slip = _decimal(slippage_fraction, "slippage_fraction")
    if not Decimal("0") <= slip < Decimal("1"):
        raise ValueError("slippage_fraction must be in [0, 1)")

    risk_budget = equity * risk
    # A stop-market exit is stressed adversely; limit entry remains at its limit.
    adverse_stop = stop * (Decimal("1") - slip if stop < entry else Decimal("1") + slip)
    per_contract_stop = abs(entry - adverse_stop) * spec.contract_value
    rate = spec.taker_commission_rate if fee_role == "taker" else spec.maker_commission_rate
    per_contract_entry_fee = entry * spec.contract_value * rate
    per_contract_exit_fee = adverse_stop * spec.contract_value * rate
    per_contract_fees = (per_contract_entry_fee + per_contract_exit_fee) * (Decimal("1") + GST_RATE)
    per_contract_risk = per_contract_stop + per_contract_fees
    raw_contracts = int((risk_budget / per_contract_risk).to_integral_value(rounding=ROUND_FLOOR))
    contracts = min(raw_contracts, spec.position_size_limit)
    stop_loss = per_contract_stop * contracts
    entry_fee = per_contract_entry_fee * contracts
    exit_fee = per_contract_exit_fee * contracts
    gst = (entry_fee + exit_fee) * GST_RATE
    total = stop_loss + entry_fee + exit_fee + gst
    return ContractSizing(
        contracts=contracts, risk_budget_usd=risk_budget,
        estimated_stop_loss_usd=stop_loss,
        estimated_entry_fee_usd=entry_fee + entry_fee * GST_RATE,
        estimated_exit_fee_usd=exit_fee + exit_fee * GST_RATE,
        estimated_total_risk_usd=total,
        capped_by_position_limit=raw_contracts > spec.position_size_limit,
    )


@dataclass(frozen=True)
class ExitFill:
    price: Decimal
    position_fraction: Decimal
    role: str = "taker"


@dataclass(frozen=True)
class NetTradeCost:
    gross_pnl_usd: Decimal
    fees_including_gst_usd: Decimal
    net_pnl_usd: Decimal
    initial_stop_risk_usd: Decimal
    net_r: Decimal
    slippage_fraction: Decimal


def calculate_net_trade_result(
    spec: DeltaProductSpec,
    side: str,
    contracts: int,
    entry_price: Decimal | str | float,
    stop_price: Decimal | str | float,
    exits: list[ExitFill] | tuple[ExitFill, ...],
    slippage_fraction: Decimal | str | float,
    entry_role: str = "taker",
) -> NetTradeCost:
    """Calculate net R with adverse exit-only slippage and fee GST.

    Entry is a limit fill and remains at its limit price; slippage is applied
    adversely to each exit fill. Taker is the conservative default because
    OHLC candles cannot prove maker execution. Exit fractions must close 100%
    of the position. This is a deterministic stress model, not order-book
    microstructure simulation.
    """
    _require_usd_settlement(spec)
    if side not in ("long", "short"):
        raise ValueError("side must be long or short")
    if isinstance(contracts, bool) or not isinstance(contracts, int) or contracts <= 0:
        raise ValueError("contracts must be a positive integer")
    entry = _decimal(entry_price, "entry_price")
    stop = _decimal(stop_price, "stop_price")
    slip = _decimal(slippage_fraction, "slippage_fraction")
    if entry <= 0 or stop <= 0 or entry == stop:
        raise ValueError("entry and stop must be positive and different")
    if not Decimal("0") <= slip < Decimal("1"):
        raise ValueError("slippage_fraction must be in [0, 1)")
    if entry_role not in ("maker", "taker"):
        raise ValueError("entry_role must be maker or taker")
    if not exits:
        raise ValueError("at least one exit fill is required")

    total_fraction = sum((_decimal(x.position_fraction, "position_fraction") for x in exits), Decimal("0"))
    if total_fraction != Decimal("1"):
        raise ValueError("exit fractions must sum exactly to one")

    multiplier = spec.contract_value * contracts
    risk_usd = abs(entry - stop) * multiplier
    direction = Decimal("1") if side == "long" else Decimal("-1")
    entry_rate = spec.maker_commission_rate if entry_role == "maker" else spec.taker_commission_rate
    entry_fee = entry * multiplier * entry_rate
    gross = Decimal("0")
    exit_fees = Decimal("0")

    for exit_fill in exits:
        price = _decimal(exit_fill.price, "exit price")
        fraction = _decimal(exit_fill.position_fraction, "position_fraction")
        if price <= 0 or fraction <= 0:
            raise ValueError("exit price and position fraction must be positive")
        if exit_fill.role not in ("maker", "taker"):
            raise ValueError("exit role must be maker or taker")
        # Long positions exit by selling; short positions exit by buying.
        adjusted = price * (Decimal("1") - slip if side == "long" else Decimal("1") + slip)
        gross += direction * (adjusted - entry) * multiplier * fraction
        rate = spec.maker_commission_rate if exit_fill.role == "maker" else spec.taker_commission_rate
        exit_fees += adjusted * multiplier * fraction * rate

    gst = (entry_fee + exit_fees) * GST_RATE
    total_fees = entry_fee + exit_fees + gst
    net = gross - total_fees
    return NetTradeCost(
        gross_pnl_usd=gross, fees_including_gst_usd=total_fees,
        net_pnl_usd=net, initial_stop_risk_usd=risk_usd,
        net_r=net / risk_usd, slippage_fraction=slip,
    )


def approved_slippage_sensitivity(
    spec: DeltaProductSpec,
    side: str,
    contracts: int,
    entry_price: Decimal | str | float,
    stop_price: Decimal | str | float,
    exits: list[ExitFill] | tuple[ExitFill, ...],
    entry_role: str = "taker",
) -> dict[str, NetTradeCost]:
    """Run the user's approved 0.05%, 0.10%, and 0.20% exit-slip scenarios."""
    scenarios = (Decimal("0.0005"), Decimal("0.0010"), Decimal("0.0020"))
    return {
        f"{(scenario * 100):.2f}%": calculate_net_trade_result(
            spec, side, contracts, entry_price, stop_price, exits, scenario, entry_role
        )
        for scenario in scenarios
    }


@dataclass(frozen=True)
class DeltaProductSnapshot:
    retrieved_at_utc: str
    source_url: str
    specs: dict[str, DeltaProductSpec]
    missing_symbols: tuple[str, ...]


def fetch_delta_product_snapshot(timeout_seconds: float = 10.0) -> DeltaProductSnapshot:
    """Fetch a public read-only Delta India product snapshot for approved symbols."""
    if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)) or timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be positive")
    response = requests.get(
        DELTA_INDIA_PRODUCTS_URL,
        params={"contract_types": "perpetual_futures", "states": "live"},
        headers={"Accept": "application/json"},
        timeout=timeout_seconds,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, Mapping) or payload.get("success") is not True:
        raise ValueError("Delta products API returned an unsuccessful response")
    products = payload.get("result")
    if not isinstance(products, list):
        raise ValueError("Delta products API result must be a list")

    by_symbol: dict[str, DeltaProductSpec] = {}
    for raw in products:
        if not isinstance(raw, Mapping) or raw.get("symbol") not in SYMBOLS:
            continue
        symbol = raw["symbol"]
        if symbol in by_symbol:
            raise ValueError(f"duplicate Delta product returned for {symbol}")
        by_symbol[symbol] = DeltaProductSpec.from_product(raw)

    return DeltaProductSnapshot(
        retrieved_at_utc=datetime.now(timezone.utc).isoformat(),
        source_url=DELTA_INDIA_PRODUCTS_URL,
        specs=by_symbol,
        missing_symbols=tuple(symbol for symbol in SYMBOLS if symbol not in by_symbol),
    )
