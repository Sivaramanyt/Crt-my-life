# Delta product metadata and backtest cost model

The backtest must not assume that all USD perpetual contracts share the same
contract multiplier, tick size, or commission rate.

## Official source

Use the public Delta Exchange India Products API:

- Endpoint: `GET https://api.india.delta.exchange/v2/products`
- Official API documentation: https://docs.delta.exchange/
- Contract fields consumed: `id`, `symbol`, `contract_type`, `notional_type`,
  `state`, `trading_status`, `contract_value`, `contract_unit_currency`,
  `tick_size`, `maker_commission_rate`, `taker_commission_rate`,
  `position_size_limit`, `underlying_asset.symbol`,
  `quoting_asset.symbol`, and `settling_asset.symbol`.
- Only the currently approved non-gold symbols are accepted. Products must be
  live, operational, `perpetual_futures`, vanilla, USD quoted/settled, and
  have an underlying matching the symbol. Inverse/quanto/option/spot products
  are rejected rather than approximated. The settlement asset is recorded
  independently; a product that does not settle in USD remains visible in
  metadata but is blocked from USD sizing/P&L until an explicit settlement FX
  conversion model is verified.

The code accepts a captured product response. It does not silently fetch or
cache a live snapshot. A production backtest run must record the raw response,
retrieval timestamp, and source URL alongside its report so the exact inputs
are auditable. Missing or malformed fields block sizing and fee calculation.

## Contract sizing

For accepted vanilla USD-quoted linear products:

`USD stop loss per contract = abs(entry - stop) * contract_value`

Contracts are floored to whole contracts and capped by
`position_size_limit`. Sizing includes estimated entry and stop-exit
commissions plus 18% GST on those commissions, and defaults to taker rates
because OHLC candles cannot establish maker execution. If one contract
exceeds the risk budget, the result is zero contracts; the caller must reject
the trade rather than round up.

No leverage or margin assumption is used in risk sizing. This sizing math is
permitted only when the product settlement asset is USD. Delta India product
pages can show an INR effective settlement/margin currency; for such a
contract, USD P&L and USD risk conversion are blocked until a time-aligned
USD/settlement FX conversion source and rule are explicitly verified.

## Fees and slippage

Round-trip fees use the selected maker/taker commission rates on each leg's
notional, then add 18% GST to the trading fees. The default is taker on both
legs unless execution role is independently known. Account-specific offers,
discounts, and fee tiers are not inferred.

The approved slippage sensitivity cases are 0.05%, 0.10%, and 0.20%.
Because the strategy entry is a limit order, the model keeps entry at the
limit price and applies adverse slippage to exit fills only. This is a
deterministic stress assumption, not a simulation of order-book queue
position, spread, partial fills, or market impact. Reports must label it
accordingly.

The public Delta fee help page states that 18% GST applies to calculated
trading fees. Fee schedules and product specifications can change; refresh
and preserve the product snapshot for each new backtest.

## Safety

This module is offline-only. It does not authenticate, query account data,
place orders, or enable live trading. XAUTUSD remains excluded. No USD P&L
should be published unless every traded symbol has a verified product
snapshot and every simulated trade has a valid non-zero contract quantity.
