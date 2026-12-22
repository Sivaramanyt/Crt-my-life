"""End-to-end offline coordinator from historical candle documents to trade replay.

This module never repairs candles. It preserves expected-range gaps, runs the
automatic multi-timeframe detector separately per contiguous segment, and
passes only segment-local setup candidates to the portfolio simulator.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence
from decimal import Decimal

from backtest_portfolio_replay import (
    PortfolioReplayResult, PortfolioSetup, run_portfolio_replay,
    run_portfolio_slippage_sensitivity, run_portfolio_parameter_sensitivity,
)
from delta_product_specs import DeltaProductSpec
from backtest_replay import (
    GapSafeReplay, ReplayCandle, build_gap_safe_replay,
    replay_candles_from_documents,
)
from gap_safe_strategy_replay import run_gap_safe_strategy_replay
from strategy_engine import Candle, SYMBOLS


@dataclass(frozen=True)
class MarketReplayInput:
    symbol: str
    four_hour_documents: Sequence[dict[str, Any]]
    fifteen_minute_documents: Sequence[dict[str, Any]]
    four_hour_expected_start: int | None = None
    four_hour_expected_end: int | None = None
    fifteen_minute_expected_start: int | None = None
    fifteen_minute_expected_end: int | None = None


@dataclass(frozen=True)
class MarketReplayDiagnostics:
    symbol: str
    four_hour: dict[str, Any]
    fifteen_minute: dict[str, Any]
    detected_setup_count: int


@dataclass(frozen=True)
class HistoricalPortfolioReplay:
    diagnostics: tuple[MarketReplayDiagnostics, ...]
    portfolio: PortfolioReplayResult
    full_history_complete: bool
    costed_scenarios: dict[str, PortfolioReplayResult] | None = None
    parameter_sensitivity: dict[str, PortfolioReplayResult] | None = None
    missing_product_specs: tuple[str, ...] = ()
    unsupported_product_specs: tuple[str, ...] = ()
    product_snapshot_at_utc: str | None = None
    product_source_url: str | None = None
    product_metadata_error: str | None = None
    mode: str = "partial-history-diagnostic-offline"
    trading_enabled: bool = False


def _to_strategy(candle: ReplayCandle) -> Candle:
    return Candle(
        time=candle.time, open=candle.open, high=candle.high,
        low=candle.low, close=candle.close, volume=candle.volume,
    )


def _build_replay(
    documents: Sequence[dict[str, Any]],
    interval: int,
    expected_start: int | None,
    expected_end: int | None,
) -> GapSafeReplay:
    candles = replay_candles_from_documents(documents)
    return build_gap_safe_replay(
        candles, interval, expected_start=expected_start, expected_end=expected_end
    )


def run_historical_portfolio_replay(
    markets: Sequence[MarketReplayInput],
    product_specs: Mapping[str, DeltaProductSpec] | None = None,
    product_snapshot_at_utc: str | None = None,
    product_source_url: str | None = None,
    product_metadata_error: str | None = None,
) -> HistoricalPortfolioReplay:
    """Run gap-safe setup discovery and chronological portfolio replay.

    All provided markets are diagnostics, not an assertion of complete
    12-month history. Full-history completeness is true only if every market
    has both timeframes gap-free with non-empty expected ranges.
    """
    seen: set[str] = set()
    portfolio_candidates: list[PortfolioSetup] = []
    diagnostics: list[MarketReplayDiagnostics] = []
    all_complete = bool(markets)

    for market in markets:
        if market.symbol not in SYMBOLS:
            raise ValueError("market symbol is not an approved trading candidate")
        if market.symbol in seen:
            raise ValueError("duplicate market input")
        seen.add(market.symbol)

        four_hour = _build_replay(
            market.four_hour_documents, 14_400,
            market.four_hour_expected_start, market.four_hour_expected_end,
        )
        fifteen_minute = _build_replay(
            market.fifteen_minute_documents, 900,
            market.fifteen_minute_expected_start, market.fifteen_minute_expected_end,
        )
        setup_result = run_gap_safe_strategy_replay(
            market.symbol, four_hour, fifteen_minute
        )

        for linked in setup_result.setups:
            source_segment = fifteen_minute.segments[linked.fifteen_minute_segment_index]
            segment_candles = tuple(_to_strategy(c) for c in source_segment.candles)
            crt_close = linked.crt_context.crt_time + 14_400
            eligible = tuple(c for c in segment_candles if c.time >= crt_close)
            if not eligible:
                continue
            portfolio_candidates.append(PortfolioSetup(
                setup=linked.setup,
                candles=eligible,
                crt_midpoint=linked.crt_context.midpoint,
                source_order=len(portfolio_candidates),
            ))

        four_hour_report = four_hour.to_dict()
        fifteen_minute_report = fifteen_minute.to_dict()
        diagnostics.append(MarketReplayDiagnostics(
            symbol=market.symbol,
            four_hour=four_hour_report,
            fifteen_minute=fifteen_minute_report,
            detected_setup_count=setup_result.setup_count,
        ))
        complete = (
            four_hour.expected_candles is not None
            and fifteen_minute.expected_candles is not None
            and four_hour.is_contiguous and fifteen_minute.is_contiguous
            and bool(four_hour.segments) and bool(fifteen_minute.segments)
        )
        all_complete = all_complete and complete

    portfolio = run_portfolio_replay(portfolio_candidates)
    missing_specs = tuple(
        market.symbol for market in markets
        if product_specs is None or market.symbol not in product_specs
    )
    unsupported_specs = tuple(
        market.symbol for market in markets
        if product_specs is not None and market.symbol in product_specs
        and not product_specs[market.symbol].usd_cost_model_supported
    )
    costed = None
    parameter_sensitivity = None
    if product_specs is not None and not missing_specs and not unsupported_specs:
        parameter_sensitivity = run_portfolio_parameter_sensitivity(
            portfolio_candidates, product_specs,
            starting_equity_usd=Decimal("1000"),
        )
        costed = {
            slip: parameter_sensitivity[f"{slip} / 1.0% risk"]
            for slip in ("0.05%", "0.10%", "0.20%")
        }
    return HistoricalPortfolioReplay(
        diagnostics=tuple(diagnostics),
        portfolio=portfolio,
        full_history_complete=all_complete,
        costed_scenarios=costed,
        parameter_sensitivity=parameter_sensitivity,
        missing_product_specs=missing_specs,
        unsupported_product_specs=unsupported_specs,
        product_snapshot_at_utc=product_snapshot_at_utc,
        product_source_url=product_source_url,
        product_metadata_error=product_metadata_error,
    )
