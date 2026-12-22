"""Deterministic orchestration of the CRT-TBS setup detectors.

Swing levels are selected automatically from already closed 15M candles.
Callers must pass one contiguous segment; gaps must be split before replay.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from backtest_integration import pending_order_from_confirmed_cisd
from backtest_simulator import PendingLimitOrder
from cisd_detector import CISDEvent, detect_cisd_after_model1
from crt_context_detector import CRTContext
from model1_detector import Model1Event, detect_model1_for_displacement
from strategy_engine import Candle
from swing_selection import precompute_confirmed_swings, select_confirmed_swing
from tbs_detector import TBSEvent, detect_tbs_events


@dataclass(frozen=True)
class DisplacementCandidate:
    """Index of a candidate displacement candle in the closed-candle segment."""

    candle_index: int


@dataclass(frozen=True)
class PipelineSetup:
    """A complete setup candidate with an offline pending Model #1 limit."""

    symbol: str
    crt_context: CRTContext
    tbs_event: TBSEvent
    model1_event: Model1Event
    cisd_event: CISDEvent
    pending_order: PendingLimitOrder


def build_setup_candidates(
    symbol: str,
    crt_context: CRTContext,
    candles_15m: Sequence[Candle],
    displacement_candidates: Sequence[DisplacementCandidate],
) -> tuple[PipelineSetup, ...]:
    """Wire each TBS to the first valid Model #1/CISD/order in time order.

    For each TBS, select the latest previously confirmed swing high for a
    long setup or swing low for a short setup. A missing eligible pivot
    rejects that displacement candidate. The pivot's right-hand confirmation
    candle must close strictly before displacement; no swing price is supplied
    by the caller. One setup is emitted per TBS event.
    """
    ordered = sorted(displacement_candidates, key=lambda item: item.candle_index)
    indices = [item.candle_index for item in ordered]
    if len(indices) != len(set(indices)):
        raise ValueError("displacement candidate indices must be unique")

    tbs_events = detect_tbs_events(candles_15m, crt_context)
    confirmed_swings = precompute_confirmed_swings(candles_15m)
    setups: list[PipelineSetup] = []

    for tbs in tbs_events:
        for candidate in ordered:
            if candidate.candle_index <= tbs.candle_index:
                continue
            pivot = select_confirmed_swing(
                candles_15m, candidate.candle_index, tbs.side,
                confirmed_swings=confirmed_swings,
            )
            if pivot is None:
                continue
            model1 = detect_model1_for_displacement(
                candles_15m, tbs, candidate.candle_index, pivot.price,
                segment_validated=True,
            )
            if model1 is None:
                continue
            cisd = detect_cisd_after_model1(
                candles_15m, model1, segment_validated=True
            )
            if cisd is None:
                continue

            model1_candle = candles_15m[model1.model1_index]
            cisd_candle = candles_15m[cisd.cisd_index]
            subsequent = candles_15m[model1.model1_index + 1:cisd.cisd_index + 1]
            order = pending_order_from_confirmed_cisd(
                symbol, model1.side, model1_candle, cisd_candle, subsequent
            )
            if order is None:
                continue
            setups.append(PipelineSetup(
                symbol=symbol,
                crt_context=crt_context,
                tbs_event=tbs,
                model1_event=model1,
                cisd_event=cisd,
                pending_order=order,
            ))
            break

    return tuple(setups)
