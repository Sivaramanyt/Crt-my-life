"""Chronological offline portfolio replay for CRT-TBS setup candidates.

The runner consumes detector-produced PipelineSetup objects tied to their exact
contiguous 15M candle segments. It simulates pending fills, trade exits, and
the approved daily/global gates. It never places exchange orders. With verified
USD-settled product metadata it also sizes contracts and applies fees/GST and
adverse exit slippage; without metadata it reports gross price-based R only.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from math import isfinite
from typing import Mapping, Sequence

from backtest_simulator import Candle as SimCandle, PendingLimitOrder, limit_order_filled
from backtest_trade import FilledTradeLevels, build_filled_trade_levels
from backtest_trade_management import (
    ExitEvent, TradeManagementState, initial_trade_management_state,
    process_trade_candle,
)
from daily_trade_gate import DailyGlobalTradeGate
from strategy_engine import Candle as StrategyCandle, SYMBOLS, stop_loss_price
from delta_product_specs import (
    DeltaProductSpec, ExitFill, calculate_net_trade_result, size_linear_contracts,
)
from strategy_pipeline import PipelineSetup

INTERVAL_SECONDS = 900
PENDING_EXPIRY_CANDLES = 12


@dataclass(frozen=True)
class PortfolioSetup:
    """A detector result plus the exact contiguous 15M segment that produced it."""

    setup: PipelineSetup
    candles: Sequence[StrategyCandle]
    crt_midpoint: float
    source_order: int = 0


@dataclass(frozen=True)
class SimulatedTrade:
    symbol: str
    side: str
    created_at: int
    filled_at: int
    closed_at: int
    entry_price: float
    stop_price: float
    target_price: float
    exit_events: tuple[ExitEvent, ...]
    gross_r: float
    outcome: str
    contracts: int | None = None
    net_r: float | None = None
    net_pnl_usd: float | None = None
    fees_usd: float | None = None
    risk_budget_usd: float | None = None
    slippage_fraction: float | None = None


@dataclass(frozen=True)
class PortfolioReplayResult:
    trades: tuple[SimulatedTrade, ...]
    rejected_setups: tuple[dict, ...]
    expired_orders: int
    unfilled_orders: int
    open_trade: dict | None
    mode: str = "offline-price-based-R-before-fees-and-slippage"
    trading_enabled: bool = False
    ending_equity_usd: float | None = None


def _sim_candle(candle: StrategyCandle) -> SimCandle:
    result = SimCandle(candle.time, candle.open, candle.high, candle.low, candle.close)
    result.validate()
    return result


def _validate_input(item: PortfolioSetup) -> None:
    setup = item.setup
    if setup.symbol not in SYMBOLS:
        raise ValueError("setup symbol is not an approved trading candidate")
    if not isfinite(float(item.crt_midpoint)):
        raise ValueError("CRT midpoint must be finite")
    if not item.candles:
        raise ValueError("15M candle segment is required")
    previous = None
    for candle in item.candles:
        if isinstance(candle.time, bool) or not isinstance(candle.time, int) or candle.time < 0:
            raise ValueError("15M candle timestamps must be non-negative integers")
        if candle.time % INTERVAL_SECONDS:
            raise ValueError("15M candle timestamps must be interval-aligned")
        if previous is not None and candle.time != previous + INTERVAL_SECONDS:
            raise ValueError("15M candle segment must be contiguous; split at gaps")
        _sim_candle(candle)
        previous = candle.time
    order = setup.pending_order
    if not isinstance(order, PendingLimitOrder):
        raise ValueError("setup must contain a PendingLimitOrder")
    if order.created_at != setup.cisd_event.cisd_time:
        raise ValueError("pending order timestamp must match confirmed CISD")
    if order.side != setup.model1_event.side or order.limit_price != setup.model1_event.model1_candle.open:
        raise ValueError("pending order does not match Model #1 event")
    if not any(c.time == order.created_at for c in item.candles):
        raise ValueError("CISD candle is absent from the supplied segment")
    model1_candle = setup.model1_event.model1_candle
    if model1_candle.time >= order.created_at or model1_candle not in item.candles:
        raise ValueError("Model #1 candle must precede CISD and belong to this segment")


def _realized_r(levels: FilledTradeLevels, events: Sequence[ExitEvent]) -> float:
    direction = 1.0 if levels.side == "long" else -1.0
    return sum(
        direction * (event.price - levels.entry_price)
        / levels.risk_per_unit * event.position_fraction
        for event in events
    )


def run_portfolio_replay(
    candidates: Sequence[PortfolioSetup],
    product_specs: Mapping[str, DeltaProductSpec] | None = None,
    starting_equity_usd: Decimal | str | float = Decimal("1000"),
    risk_fraction: Decimal | str | float = Decimal("0.01"),
    slippage_fraction: Decimal | str | float = Decimal("0"),
) -> PortfolioReplayResult:
    """Replay setup candidates in CISD-time order with deterministic tie breaks.

    Each candidate is processed against only its own contiguous segment.
    Candidates arising while an earlier pending order or position is active
    are rejected. An unfilled order is evaluated on up to 12 subsequent bars;
    the 12th bar may fill, otherwise it expires. A filled position is managed
    on bars strictly after its fill bar. An unresolved open position blocks
    every later candidate. With verified product specs, whole-contract sizing,
    fees, GST, and adverse exit-only slippage are applied before daily gates.
    """
    equity = Decimal(str(starting_equity_usd))
    risk = Decimal(str(risk_fraction))
    slip = Decimal(str(slippage_fraction))
    if product_specs is not None:
        if not equity.is_finite() or equity <= 0:
            raise ValueError("starting_equity_usd must be finite and positive")
        if not risk.is_finite() or not Decimal("0") < risk <= Decimal("1"):
            raise ValueError("risk_fraction must be in (0, 1]")
        if not slip.is_finite() or not Decimal("0") <= slip < Decimal("1"):
            raise ValueError("slippage_fraction must be in [0, 1)")
    items = list(candidates)
    for item in items:
        _validate_input(item)
    items.sort(key=lambda item: (
        item.setup.pending_order.created_at, item.source_order,
        item.setup.symbol,
    ))

    gate = DailyGlobalTradeGate()
    trades: list[SimulatedTrade] = []
    rejected: list[dict] = []
    expired = unfilled = 0
    busy_until = -1
    unresolved: dict | None = None

    for item in items:
        setup = item.setup
        order = setup.pending_order
        created_at = order.created_at

        if product_specs is not None and equity <= 0:
            rejected.append({
                "symbol": setup.symbol, "created_at": created_at,
                "reason": "simulated_equity_depleted",
            })
            continue
        if unresolved is not None or created_at < busy_until:
            rejected.append({
                "symbol": setup.symbol, "created_at": created_at,
                "reason": "global_pending_or_open_slot_busy",
            })
            continue
        spec = None
        sizing = None
        if product_specs is not None:
            spec = product_specs.get(setup.symbol)
            if spec is None:
                rejected.append({
                    "symbol": setup.symbol, "created_at": created_at,
                    "reason": "missing_verified_product_spec",
                })
                continue
            model1 = setup.model1_event.model1_candle
            estimated_stop = stop_loss_price(
                order.side, order.limit_price, model1.high, model1.low
            )
            sizing = size_linear_contracts(
                spec, equity, risk, Decimal(str(order.limit_price)),
                Decimal(str(estimated_stop)), slippage_fraction=slip,
            )
            if sizing.contracts <= 0:
                rejected.append({
                    "symbol": setup.symbol, "created_at": created_at,
                    "reason": "risk_budget_below_minimum_contract",
                })
                continue

        if not gate.reserve_pending(created_at):
            rejected.append({
                "symbol": setup.symbol, "created_at": created_at,
                "reason": "daily_or_global_gate_locked",
            })
            continue

        cisd_index = next(i for i, candle in enumerate(item.candles)
                          if candle.time == created_at)
        fill_index = None
        last_pending_index = min(
            len(item.candles) - 1, cisd_index + PENDING_EXPIRY_CANDLES
        )
        for index in range(cisd_index + 1, last_pending_index + 1):
            if limit_order_filled(order, _sim_candle(item.candles[index])):
                fill_index = index
                break

        if fill_index is None:
            gate.cancel_pending()
            examined = last_pending_index - cisd_index
            if examined >= PENDING_EXPIRY_CANDLES:
                expired += 1
                busy_until = item.candles[last_pending_index].time + 1
            else:
                unfilled += 1
                busy_until = item.candles[-1].time + 1
            continue

        fill_bar = item.candles[fill_index]
        levels = build_filled_trade_levels(
            order, _sim_candle(fill_bar), setup.model1_event.model1_candle
        )
        if levels is None:
            raise AssertionError("strictly filled order did not produce trade levels")
        gate.mark_filled(fill_bar.time)
        state: TradeManagementState = initial_trade_management_state(levels)
        all_events: list[ExitEvent] = []
        close_time = None

        for candle in item.candles[fill_index + 1:]:
            state, emitted = process_trade_candle(
                levels, item.crt_midpoint, state, _sim_candle(candle)
            )
            all_events.extend(emitted)
            if state.closed:
                close_time = candle.time
                break

        if close_time is None:
            unresolved = {
                "symbol": setup.symbol, "side": order.side,
                "filled_at": levels.filled_at,
                "remaining_fraction": state.remaining_fraction,
                "status": "open_at_segment_end",
            }
            busy_until = 2**63 - 1
            break

        gross_r = _realized_r(levels, all_events)
        net_r = net_pnl = fees = None
        contracts = risk_budget = None
        if spec is not None and sizing is not None:
            cost = calculate_net_trade_result(
                spec, order.side, sizing.contracts,
                Decimal(str(levels.entry_price)), Decimal(str(levels.stop_price)),
                tuple(ExitFill(
                    price=Decimal(str(event.price)),
                    position_fraction=Decimal(str(event.position_fraction)),
                    role="taker",
                ) for event in all_events),
                slip,
                entry_role="taker",
            )
            net_r = float(cost.net_r)
            net_pnl = float(cost.net_pnl_usd)
            fees = float(cost.fees_including_gst_usd)
            contracts = sizing.contracts
            risk_budget = float(sizing.risk_budget_usd)
            outcome_r = net_r
            equity = max(Decimal("0"), equity + cost.net_pnl_usd)
        else:
            outcome_r = gross_r
        outcome = "win" if outcome_r > 0 else ("breakeven" if outcome_r == 0 else "stop")
        gate.close_trade(outcome)
        trades.append(SimulatedTrade(
            symbol=setup.symbol, side=order.side, created_at=created_at,
            filled_at=levels.filled_at, closed_at=close_time,
            entry_price=levels.entry_price, stop_price=levels.stop_price,
            target_price=levels.target_price, exit_events=tuple(all_events),
            gross_r=gross_r, outcome=outcome, contracts=contracts,
            net_r=net_r, net_pnl_usd=net_pnl, fees_usd=fees,
            risk_budget_usd=risk_budget,
            slippage_fraction=float(slip) if spec is not None else None,
        ))
        busy_until = close_time

    return PortfolioReplayResult(
        trades=tuple(trades), rejected_setups=tuple(rejected),
        expired_orders=expired, unfilled_orders=unfilled,
        open_trade=unresolved,
        mode=("offline-costed-net-R" if product_specs is not None else "offline-price-based-R-before-fees-and-slippage"),
        ending_equity_usd=float(equity) if product_specs is not None else None,
    )



def run_portfolio_slippage_sensitivity(
    candidates: Sequence[PortfolioSetup],
    product_specs: Mapping[str, DeltaProductSpec],
    starting_equity_usd: Decimal | str | float = Decimal("1000"),
    risk_fraction: Decimal | str | float = Decimal("0.01"),
) -> dict[str, PortfolioReplayResult]:
    """Run separate cost-aware portfolio replays for all approved slippage cases.

    Each scenario is replayed from the same starting equity. Because net wins
    and losses control the daily gate, each scenario can legitimately produce
    a different sequence of accepted trades.
    """
    candidate_items = tuple(candidates)
    missing = sorted({item.setup.symbol for item in candidate_items} - set(product_specs))
    if missing:
        raise ValueError(f"missing verified product specs for: {', '.join(missing)}")
    scenarios = (
        ("0.05%", Decimal("0.0005")),
        ("0.10%", Decimal("0.0010")),
        ("0.20%", Decimal("0.0020")),
    )
    return {
        label: run_portfolio_replay(
            candidate_items, product_specs=product_specs,
            starting_equity_usd=starting_equity_usd,
            risk_fraction=risk_fraction, slippage_fraction=slippage,
        )
        for label, slippage in scenarios
    }



def run_portfolio_parameter_sensitivity(
    candidates: Sequence[PortfolioSetup],
    product_specs: Mapping[str, DeltaProductSpec],
    starting_equity_usd: Decimal | str | float = Decimal("1000"),
) -> dict[str, PortfolioReplayResult]:
    """Run the full 3 slippage x 3 risk-fraction costed sensitivity grid."""
    candidate_items = tuple(candidates)
    missing = sorted({item.setup.symbol for item in candidate_items} - set(product_specs))
    if missing:
        raise ValueError(f"missing verified product specs for: {', '.join(missing)}")
    slippages = (
        ("0.05%", Decimal("0.0005")),
        ("0.10%", Decimal("0.0010")),
        ("0.20%", Decimal("0.0020")),
    )
    risks = (
        ("0.5%", Decimal("0.005")),
        ("1.0%", Decimal("0.01")),
        ("2.0%", Decimal("0.02")),
    )
    results = {}
    for slip_label, slip in slippages:
        for risk_label, risk in risks:
            results[f"{slip_label} / {risk_label} risk"] = run_portfolio_replay(
                candidate_items, product_specs=product_specs,
                starting_equity_usd=starting_equity_usd,
                risk_fraction=risk, slippage_fraction=slip,
            )
    return results
