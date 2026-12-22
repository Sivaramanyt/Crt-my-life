"""Read-only forward CRT-TBS signal scanner using fresh, closed Delta candles.

This module derives recent setup candidates from public market data only. It
never reads credentials, writes to MongoDB, or creates exchange orders.
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Sequence

import requests

from backtest_simulator import Candle as ExecutionCandle, PendingLimitOrder, limit_order_filled, pending_order_expired
from multi_timeframe_pipeline import build_multi_timeframe_setups
from strategy_engine import (
    Candle,
    SYMBOLS,
    stop_loss_price,
    target_price,
)

BASE_URL = "https://api.india.delta.exchange"
TIMEFRAMES = {"4h": 14_400, "15m": 900}
LOOKBACK_SECONDS = {"4h": 45 * 86_400, "15m": 14 * 86_400}
HTTP_TIMEOUT = 15
MAX_SIGNALS = 25
MAX_PENDING_CANDLES = 12


def _fetch_closed_candles(
    symbol: str, resolution: str, now: int
) -> tuple[list[Candle], int, list[str]]:
    interval = TIMEFRAMES[resolution]
    response = requests.get(
        f"{BASE_URL}/v2/history/candles",
        params={
            "resolution": resolution,
            "symbol": symbol,
            "start": now - LOOKBACK_SECONDS[resolution],
            "end": now,
        },
        timeout=HTTP_TIMEOUT,
        headers={
            "Accept": "application/json",
            "User-Agent": "CRT-TBS-ForwardSignalMonitor/0.1",
        },
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or payload.get("success") is not True:
        raise ValueError("Delta returned an unsuccessful candle response")
    rows = payload.get("result")
    if not isinstance(rows, list):
        raise ValueError("Delta candle response did not contain a result list")

    unique: dict[int, Candle] = {}
    invalid = 0
    for row in rows:
        try:
            stamp = int(row["time"])
            values = [float(row[key]) for key in ("open", "high", "low", "close", "volume")]
            open_, high, low, close, volume = values
            if stamp < 0 or stamp % interval:
                raise ValueError("invalid candle timestamp")
            if any(not (value == value and abs(value) != float("inf")) for value in values):
                raise ValueError("non-finite OHLCV value")
            if low > min(open_, close) or high < max(open_, close) or low > high or volume < 0:
                raise ValueError("invalid OHLCV relationship")
            # Delta timestamps identify candle starts; unfinished candles are excluded.
            if stamp + interval > now:
                continue
            unique[stamp] = Candle(
                time=stamp, open=open_, high=high, low=low, close=close, volume=volume
            )
        except (KeyError, TypeError, ValueError, OverflowError):
            invalid += 1

    candles = [unique[key] for key in sorted(unique)]
    warnings = [f"{invalid} malformed row(s) ignored"] if invalid else []
    if not candles:
        warnings.append("No fully closed candles returned")
    return candles, len(rows), warnings


def split_contiguous_segments(
    candles: Sequence[Candle], interval_seconds: int
) -> list[list[Candle]]:
    """Split at every missing interval; never bridge a data gap."""
    segments: list[list[Candle]] = []
    current: list[Candle] = []
    for candle in candles:
        if current and candle.time != current[-1].time + interval_seconds:
            segments.append(current)
            current = []
        current.append(candle)
    if current:
        segments.append(current)
    return segments


def _signal_status(
    order: PendingLimitOrder, later_candles: Sequence[Candle]
) -> tuple[str, int | None, int]:
    """Derive pending/fill/expiry from candles strictly after order creation."""
    observed = list(later_candles[:MAX_PENDING_CANDLES])
    for index, candle in enumerate(observed, start=1):
        execution_candle = ExecutionCandle(
            time=candle.time, open=candle.open, high=candle.high,
            low=candle.low, close=candle.close
        )
        if limit_order_filled(order, execution_candle):
            return "paper_entry_filled", candle.time, index
    if pending_order_expired(len(observed)):
        return "expired_unfilled", None, len(observed)
    return "limit_entry_waiting", None, len(observed)


def _paper_exit(
    side: str, stop: float, target: float, candles: Sequence[Candle]
) -> tuple[str, int | None, float | None]:
    """Resolve a paper position from closed OHLC candles; stop wins ambiguous bars."""
    for candle in candles:
        stop_hit = candle.low <= stop if side == "long" else candle.high >= stop
        target_hit = candle.high >= target if side == "long" else candle.low <= target
        if stop_hit:
            return "paper_stop_loss_hit", candle.time, stop
        if target_hit:
            return "paper_target_hit", candle.time, target
    return "paper_position_open", None, None


def _serialize_setup(item: Any, segment: Sequence[Candle], now: int) -> dict[str, Any]:
    setup = item.setup
    order = setup.pending_order
    model1 = setup.model1_event.model1_candle
    stop = stop_loss_price(order.side, order.limit_price, model1.high, model1.low)
    target = target_price(order.limit_price, stop, order.side)
    later = [candle for candle in segment if candle.time > order.created_at]
    status, fill_time, age = _signal_status(order, later)
    exit_time = None
    exit_price = None
    if fill_time is not None:
        fill_index = next(
            (index for index, candle in enumerate(later) if candle.time == fill_time),
            None,
        )
        if fill_index is not None:
            status, exit_time, exit_price = _paper_exit(
                order.side, stop, target, later[fill_index:]
            )
    latest = segment[-1] if segment else None
    latest_closed_age = (
        max(0, now - (latest.time + TIMEFRAMES["15m"])) if latest else None
    )
    if latest_closed_age is not None and latest_closed_age > 30 * 60 and status == "limit_entry_waiting":
        status = "stale_market_data"

    signal_id = ":".join(str(value) for value in (
        setup.symbol, order.side, setup.crt_context.crt_time,
        setup.tbs_event.candle_time, model1.time, setup.cisd_event.cisd_time,
        format(order.limit_price, ".12g"),
    ))
    return {
        "signal_id": signal_id,
        "symbol": setup.symbol,
        "side": order.side,
        "status": status,
        "crt_time": setup.crt_context.crt_time,
        "crt_high": setup.crt_context.high,
        "crt_low": setup.crt_context.low,
        "crt_midpoint": setup.crt_context.midpoint,
        "tbs_time": setup.tbs_event.candle_time,
        "model1_time": model1.time,
        "cisd_time": setup.cisd_event.cisd_time,
        "entry_price": order.limit_price,
        "stop_loss": stop,
        "target_3r": target,
        "created_at": order.created_at,
        "paper_fill_time": fill_time,
        "paper_exit_time": exit_time,
        "paper_exit_price": exit_price,
        "paper_result_r": (
            ((exit_price - order.limit_price) / abs(order.limit_price - stop))
            * (1 if order.side == "long" else -1)
            if exit_price is not None else None
        ),
        "pending_candles_observed": age,
        "latest_closed_15m_time": latest.time if latest else None,
        "latest_close": latest.close if latest else None,
        "latest_closed_candle_age_seconds": latest_closed_age,
        "paper_only": True,
        "live_order_placed": False,
    }


def _scan_symbol(symbol: str, checked_at: int) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, str] | None]:
    """Fetch and analyze one approved market; isolated for bounded parallel execution."""
    try:
        four_hour, four_raw, four_warnings = _fetch_closed_candles(symbol, "4h", checked_at)
        fifteen, fifteen_raw, fifteen_warnings = _fetch_closed_candles(symbol, "15m", checked_at)
        four_segments = split_contiguous_segments(four_hour, TIMEFRAMES["4h"])
        fifteen_segments = split_contiguous_segments(fifteen, TIMEFRAMES["15m"])
        setups = build_multi_timeframe_setups(symbol, four_segments, fifteen_segments)
        recent_cutoff = checked_at - LOOKBACK_SECONDS["15m"]
        recent = [item for item in setups if item.setup.pending_order.created_at >= recent_cutoff]
        signals = [
            _serialize_setup(item, fifteen_segments[item.fifteen_minute_segment_index], checked_at)
            for item in recent
        ]
        latest_15m = fifteen[-1] if fifteen else None
        summary = {
            "symbol": symbol,
            "four_hour_closed_candles": len(four_hour),
            "four_hour_segments": len(four_segments),
            "fifteen_minute_closed_candles": len(fifteen),
            "fifteen_minute_segments": len(fifteen_segments),
            "latest_closed_15m_time": latest_15m.time if latest_15m else None,
            "latest_closed_15m_age_seconds": (
                max(0, checked_at - (latest_15m.time + TIMEFRAMES["15m"])) if latest_15m else None
            ),
            "detected_recent_setup_count": len(recent),
            "warnings": four_warnings + fifteen_warnings,
            "raw_rows": {"4h": four_raw, "15m": fifteen_raw},
        }
        return signals, summary, None
    except Exception as exc:
        error = {"symbol": symbol, "error": f"{type(exc).__name__}: {str(exc)[:240]}"}
        return [], {"symbol": symbol, "status": "scan_error", "detected_recent_setup_count": 0}, error


def _group_related_signals(signals: Sequence[dict[str, Any]], window_seconds: int = 3600) -> list[dict[str, Any]]:
    """Group near-simultaneous candidates sharing the same executable levels."""
    buckets: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for signal in signals:
        key = (signal["symbol"], signal["side"], round(float(signal["entry_price"]), 12),
               round(float(signal["stop_loss"]), 12), round(float(signal["target_3r"]), 12))
        buckets.setdefault(key, []).append(signal)
    groups: list[dict[str, Any]] = []
    for bucket in buckets.values():
        bucket.sort(key=lambda item: (item["created_at"], item["signal_id"]))
        cluster: list[dict[str, Any]] = []
        for signal in bucket:
            if cluster and signal["created_at"] - cluster[0]["created_at"] > window_seconds:
                groups.append(_represent_signal_group(cluster))
                cluster = []
            cluster.append(signal)
        if cluster:
            groups.append(_represent_signal_group(cluster))
    return groups


def _represent_signal_group(items: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Return newest representative while retaining every grouped identity."""
    representative = dict(max(items, key=lambda item: (item["created_at"], item["signal_id"])))
    representative["grouped_setup_count"] = len(items)
    representative["related_signal_ids"] = sorted(item["signal_id"] for item in items)
    representative["group_id"] = "|".join((
        representative["symbol"], representative["side"],
        format(representative["entry_price"], ".12g"),
        format(representative["stop_loss"], ".12g"),
        format(representative["target_3r"], ".12g"),
        str(min(item["created_at"] for item in items)),
    ))
    return representative


def scan_forward_signals(now: int | None = None) -> dict[str, Any]:
    """Scan approved markets concurrently; preserve deterministic output ordering."""
    checked_at = int(time.time()) if now is None else int(now)
    results: list[dict[str, Any]] = []
    market_errors: list[dict[str, str]] = []
    market_summaries: list[dict[str, Any]] = []

    # One bounded worker per approved market avoids serially waiting on ten
    # exchange requests while keeping concurrency predictable.
    with ThreadPoolExecutor(max_workers=min(5, len(SYMBOLS))) as executor:
        market_results = list(executor.map(
            lambda symbol: _scan_symbol(symbol, checked_at), SYMBOLS
        ))

    for signals, summary, error in market_results:
        results.extend(signals)
        market_summaries.append(summary)
        if error is not None:
            market_errors.append(error)

    # Exact identities are retained; related setups are grouped for display only.
    unique_results: dict[str, dict[str, Any]] = {}
    for item in results:
        unique_results.setdefault(item["signal_id"], item)
    all_signals = list(unique_results.values())
    status_counts: dict[str, int] = {}
    market_stats: dict[str, dict[str, Any]] = {}
    for item in all_signals:
        status_counts[item["status"]] = status_counts.get(item["status"], 0) + 1
        stats = market_stats.setdefault(item["symbol"], {"symbol": item["symbol"], "candidate_count": 0, "status_counts": {}})
        stats["candidate_count"] += 1
        per_status = stats["status_counts"]
        per_status[item["status"]] = per_status.get(item["status"], 0) + 1

    grouped_results = _group_related_signals(all_signals)
    status_priority = {"limit_entry_waiting": 0, "paper_position_open": 1,
        "paper_entry_filled": 2, "paper_target_hit": 3, "paper_stop_loss_hit": 4,
        "expired_unfilled": 5, "stale_market_data": 6}
    symbol_priority = {symbol: index for index, symbol in enumerate(SYMBOLS)}
    grouped_results.sort(key=lambda item: (symbol_priority.get(item["symbol"], 99),
        status_priority.get(item["status"], 99), -item["created_at"]))
    displayed_results = grouped_results[:MAX_SIGNALS]
    return {
        "status": "complete" if not market_errors else "partial",
        "checked_at_unix": checked_at,
        "mode": "read-only-forward-signal-monitor",
        "trading_enabled": False,
        "live_order_placement_enabled": False,
        "historical_performance_claim_allowed": False,
        "markets": list(SYMBOLS),
        "excluded_markets": ["XAUTUSD"],
        "signal_count": len(all_signals),
        "total_unique_signal_count": len(all_signals),
        "group_count": len(grouped_results),
        "displayed_signal_count": len(displayed_results),
        "status_counts": status_counts,
        "market_stats": [market_stats[symbol] for symbol in SYMBOLS if symbol in market_stats],
        "signals": displayed_results,
        "market_summaries": market_summaries,
        "market_errors": market_errors,
        "rules": {
            "closed_candles_only": True,
            "four_hour_lookback_days": 45,
            "fifteen_minute_lookback_days": 14,
            "pending_expiry_closed_15m_candles": MAX_PENDING_CANDLES,
            "entry_fill_rule": "strict penetration on a candle after CISD",
            "gap_handling": "split into contiguous segments; never bridge gaps",
            "entry": "Model #1 open",
            "stop_buffer_fraction": 0.0005,
            "target_multiple_r": 3,
        },
        "note": (
            "Signals are read-only research candidates derived from recent closed candles. "
            "A paper fill is a candle-based simulation, not an exchange fill. "
            "This monitor does not place orders or establish profitability."
        ),
    }
