"""Closed-candle management for CRT-TBS midpoint and 3R exits.

The manager uses conservative OHLC ordering: an active stop is evaluated
before midpoint or target. If midpoint and 3R are both touched in one candle
without a stop touch, midpoint is processed first (the nearer milestone), then
the remaining half may reach 3R in that same candle. This is an explicit
backtest assumption, not a claim about intrabar price path.
"""
from __future__ import annotations

from dataclasses import dataclass

from backtest_simulator import Candle
from backtest_trade import FilledTradeLevels


@dataclass(frozen=True)
class TradeManagementState:
    remaining_fraction: float = 1.0
    active_stop: float = 0.0
    midpoint_taken: bool = False
    closed: bool = False
    last_processed_time: int = -1


@dataclass(frozen=True)
class ExitEvent:
    time: int
    reason: str
    price: float
    position_fraction: float


def initial_trade_management_state(
    levels: FilledTradeLevels,
) -> TradeManagementState:
    """Create fresh management state for a newly filled position."""
    if levels.entry_price <= 0 or levels.risk_per_unit <= 0:
        raise ValueError("trade levels must have positive entry and risk")
    if levels.side == "long" and not levels.stop_price < levels.entry_price:
        raise ValueError("long stop must be below entry")
    if levels.side == "short" and not levels.stop_price > levels.entry_price:
        raise ValueError("short stop must be above entry")
    return TradeManagementState(active_stop=levels.stop_price)


def _stop_touched(side: str, candle: Candle, stop: float) -> bool:
    return candle.low <= stop if side == "long" else candle.high >= stop


def _midpoint_touched(side: str, candle: Candle, midpoint: float) -> bool:
    return candle.high >= midpoint if side == "long" else candle.low <= midpoint


def _target_touched(side: str, candle: Candle, target: float) -> bool:
    return candle.high >= target if side == "long" else candle.low <= target


def process_trade_candle(
    levels: FilledTradeLevels,
    crt_midpoint: float,
    state: TradeManagementState,
    candle: Candle,
) -> tuple[TradeManagementState, tuple[ExitEvent, ...]]:
    """Apply one fully closed candle to a filled trade; never infer intrabar path.

    Stop is first if stop and another exit level occur in the same candle.
    Midpoint closes 50% of the original position and moves the remainder stop
    to breakeven. The remaining position exits at 3R. A trade closed once
    cannot emit further exit events.
    """
    candle.validate()
    if state.closed or state.remaining_fraction <= 0:
        raise ValueError("cannot process a closed trade")
    if candle.time <= levels.filled_at or candle.time <= state.last_processed_time:
        raise ValueError("trade candles must be later and strictly chronological")
    if not isinstance(crt_midpoint, (int, float)) or not (
        float("-inf") < crt_midpoint < float("inf")
    ):
        raise ValueError("CRT midpoint must be finite")

    events: list[ExitEvent] = []
    side = levels.side

    # Conservative tie-break: stop wins over midpoint and target.
    if _stop_touched(side, candle, state.active_stop):
        reason = "breakeven_stop" if state.midpoint_taken else "stop"
        events.append(ExitEvent(candle.time, reason, state.active_stop,
                                state.remaining_fraction))
        return (
            TradeManagementState(0.0, state.active_stop, state.midpoint_taken,
                                 True, candle.time),
            tuple(events),
        )

    remaining = state.remaining_fraction
    active_stop = state.active_stop
    midpoint_taken = state.midpoint_taken

    midpoint_hit = not midpoint_taken and _midpoint_touched(side, candle, crt_midpoint)
    target_hit = _target_touched(side, candle, levels.target_price)

    # If 3R is reached while midpoint is not reached, close the full position.
    # When both levels are inside the same OHLC candle, retain the documented
    # conservative milestone ordering: midpoint partial first, then 3R.
    if target_hit and not midpoint_hit:
        events.append(ExitEvent(candle.time, "target_3r", levels.target_price, remaining))
        remaining = 0.0
    else:
        if midpoint_hit:
            partial = min(0.5, remaining)
            events.append(ExitEvent(candle.time, "crt_midpoint", crt_midpoint, partial))
            remaining -= partial
            midpoint_taken = True
            active_stop = levels.entry_price

        if remaining > 0 and target_hit:
            events.append(ExitEvent(candle.time, "target_3r", levels.target_price, remaining))
            remaining = 0.0

    closed = remaining <= 0
    return (
        TradeManagementState(
            remaining_fraction=remaining,
            active_stop=active_stop,
            midpoint_taken=midpoint_taken,
            closed=closed,
            last_processed_time=candle.time,
        ),
        tuple(events),
    )
