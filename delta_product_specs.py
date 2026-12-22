"""Strict Delta Exchange India perpetual-product metadata and cost math.

This module accepts a captured public /v2/products response. It does not
fetch data, authenticate, place orders, or assume that another symbol shares
XRPUSD's contract multiplier. Only vanilla USD-quoted linear perpetuals whose
underlying matches the approved symbol are accepted.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_FLOOR
from typing import Any, Mapping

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

        def asset_symbol(key: str) -> str:
            asset = raw.get(key)
            if not isinstance(asset, Mapping) or not isinstance(asset.get("symbol"), str):
                raise ValueError(f"{key}.symbol is required")
            return asset["symbol"]

        underlying = asset_symbol("underlying_asset")
        quoting = asset_symbol("quoting_asset")
        settling = asset_symbol("settling_asset")
        if underlying != symbol[:-3] or quoting != "USD" or settling != "USD":
            raise ValueError("product must be USD-quoted/settled with matching underlying")
        contract_unit = raw.get("contract_unit_currency")
        if contract_unit != underlying:
            raise ValueError("contract unit currency must match underlying asset")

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


def calculate_round_trip_fees(
    spec: DeltaProductSpec,
    contracts: int,
    entry_price: Decimal | str | float,
    exit_price: Decimal | str | float,
    entry_role: str = "taker",
    exit_role: str = "taker",
) -> RoundTripFees:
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
) -> ContractSizing:
    """Floor to whole contracts using stop loss plus conservative round-trip fees.

    Fee role defaults to taker on both legs because candle data cannot prove
    maker execution. No leverage or margin assumption is included.
    """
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

    risk_budget = equity * risk
    per_contract_stop = abs(entry - stop) * spec.contract_value
    rate = spec.taker_commission_rate if fee_role == "taker" else spec.maker_commission_rate
    per_contract_entry_fee = entry * spec.contract_value * rate
    per_contract_exit_fee = stop * spec.contract_value * rate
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
