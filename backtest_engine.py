"""Read-only XRPUSD historical-data readiness checks for Phase 4.

This module does not generate signals, simulate fills, or place orders. It only
loads stored candles and reports whether the configured 12-month dataset is
safe to pass to a separately validated backtest engine.
"""
from __future__ import annotations

import math
import os
from typing import Any

from pymongo import MongoClient

SYMBOL = "XRPUSD"
TIMEFRAMES = {"15m": 900, "4h": 14_400}
HISTORY_DAYS = 365
PROJECTION = {
    "_id": 0, "symbol": 1, "resolution": 1, "time": 1,
    "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1,
}


def analyze_candle_series(
    documents: list[dict[str, Any]],
    interval: int,
    expected_start: int | None,
    expected_end: int | None,
) -> dict[str, Any]:
    """Validate sorted candle documents and compress absent timestamps into ranges."""
    invalid = 0
    duplicates = 0
    misaligned = 0
    missing_ranges: list[dict[str, int]] = []
    previous: int | None = None
    first: int | None = None
    last: int | None = None
    missing_count = 0

    for doc in documents:
        try:
            stamp = int(doc["time"])
            values = [float(doc[key]) for key in ("open", "high", "low", "close", "volume")]
            if not all(math.isfinite(value) for value in values):
                raise ValueError("non-finite OHLCV")
            open_, high, low, close, volume = values
            if low > min(open_, close) or high < max(open_, close) or low > high or volume < 0:
                raise ValueError("invalid OHLCV")
        except (KeyError, TypeError, ValueError, OverflowError):
            invalid += 1
            continue

        if stamp % interval:
            misaligned += 1
        if previous is not None:
            if stamp == previous:
                duplicates += 1
            elif stamp > previous + interval:
                gap_start = previous + interval
                gap_end = stamp
                count = (gap_end - gap_start) // interval
                missing_count += count
                missing_ranges.append({
                    "start": gap_start,
                    "end": gap_end,
                    "missing_candles": count,
                })
        if first is None:
            first = stamp
        last = stamp
        previous = stamp

    leading_missing = trailing_missing = 0
    expected_count = None
    if expected_start is not None and expected_end is not None and expected_end >= expected_start:
        expected_count = (expected_end - expected_start) // interval
        if first is None:
            leading_missing = expected_count
        else:
            leading_missing = max(0, (first - expected_start) // interval)
            trailing_missing = max(0, (expected_end - last - interval) // interval)
        missing_count += leading_missing + trailing_missing
        if leading_missing:
            missing_ranges.insert(0, {
                "start": expected_start,
                "end": min(first if first is not None else expected_end, expected_end),
                "missing_candles": leading_missing,
            })
        if trailing_missing:
            missing_ranges.append({
                "start": last + interval if last is not None else expected_start,
                "end": expected_end,
                "missing_candles": trailing_missing,
            })

    ok = bool(documents) and invalid == 0 and duplicates == 0 and misaligned == 0 and missing_count == 0
    return {
        "symbol": SYMBOL,
        "resolution_seconds": interval,
        "documents": len(documents),
        "expected_candles": expected_count,
        "invalid_ohlcv": invalid,
        "duplicate_timestamps": duplicates,
        "misaligned_timestamps": misaligned,
        "missing_candles": missing_count,
        "leading_missing_candles": leading_missing,
        "trailing_missing_candles": trailing_missing,
        "first_timestamp": first,
        "last_timestamp": last,
        "missing_ranges": missing_ranges,
        "ready": ok,
    }


def xrpusd_backtest_readiness() -> dict[str, Any]:
    """Read XRPUSD 15m/4h candles and sync checkpoints without modifying MongoDB."""
    uri = os.getenv("MONGODB_URI")
    if not uri:
        raise RuntimeError("MONGODB_URI is not configured")

    client = MongoClient(
        uri,
        serverSelectionTimeoutMS=8000,
        connectTimeoutMS=8000,
        appname="CRT-TBS-XRPUSD-BacktestReadiness-ReadOnly",
    )
    try:
        client.admin.command("ping")
        db = client[os.getenv("MONGODB_DATABASE", "crt_tbs")]
        results = []
        for resolution, interval in TIMEFRAMES.items():
            state = db["historical_sync"].find_one(
                {"_id": f"{SYMBOL}:{resolution}"}
            ) or {}
            start, end = state.get("requested_start"), state.get("requested_end")
            docs = list(db["candles"].find(
                {"symbol": SYMBOL, "resolution": resolution}, PROJECTION
            ).sort("time", 1).batch_size(2000))
            report = analyze_candle_series(
                docs,
                interval,
                int(start) if start is not None else None,
                int(end) if end is not None else None,
            )
            report.update({
                "sync_status": state.get("status", "missing"),
                "sync_completed": state.get("status") == "completed",
                "requested_start": start,
                "requested_end": end,
            })
            report["ready"] = report["ready"] and report["sync_completed"]
            results.append(report)

        all_ready = all(item["ready"] for item in results)
        return {
            "status": "ready" if all_ready else "data_issues_found",
            "symbol": SYMBOL,
            "history_days_target": HISTORY_DAYS,
            "timeframes": results,
            "backtest_executed": False,
            "mode": "read-only",
            "trading_enabled": False,
            "note": (
                "This endpoint only reads MongoDB. It does not repair or alter candles, "
                "generate strategy signals, simulate trades, or place orders. Missing "
                "candles are never interpolated. A complete 15m and 4h dataset is required "
                "before the historical replay can be marked ready."
            ),
        }
    finally:
        client.close()
