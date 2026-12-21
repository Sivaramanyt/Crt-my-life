"""Read-only integrity checks for stored historical OHLCV candles."""
from __future__ import annotations

import math
import os
from typing import Any

from pymongo import MongoClient

SYMBOLS = ("XRPUSD", "SUIUSD", "TRXUSD", "ADAUSD", "LINKUSD", "XAUTUSD", "BTCUSD")
TIMEFRAMES = {"15m": 900, "4h": 14_400}
PROJECTION = {
    "_id": 0, "symbol": 1, "resolution": 1, "time": 1,
    "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1,
}


def analyze_candles(
    documents: list[dict[str, Any]], interval: int,
    expected_start: int | None = None, expected_end: int | None = None,
    sync_status: str | None = None,
) -> dict[str, Any]:
    """Analyze timestamp order and candle integrity without modifying source documents."""
    count = len(documents)
    invalid = duplicates = misaligned = out_of_range = 0
    interior_missing = 0
    chronological_order = True
    previous: int | None = None
    first: int | None = None
    last: int | None = None
    for doc in documents:
        try:
            stamp = int(doc["time"])
            values = [float(doc[key]) for key in ("open", "high", "low", "close", "volume")]
            if not all(math.isfinite(value) for value in values):
                raise ValueError("non-finite OHLCV")
            open_, high, low, close, volume = values
            if low > min(open_, close) or high < max(open_, close) or low > high or volume < 0:
                raise ValueError("invalid OHLCV relationship")
        except (KeyError, TypeError, ValueError, OverflowError):
            invalid += 1
            try:
                stamp = int(doc["time"])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue

        if stamp % interval:
            misaligned += 1
        if expected_start is not None and stamp < expected_start:
            out_of_range += 1
        if expected_end is not None and stamp >= expected_end:
            out_of_range += 1
        if previous is not None:
            if stamp == previous:
                duplicates += 1
            elif stamp < previous:
                chronological_order = False
            else:
                interior_missing += max(0, (stamp - previous) // interval - 1)
        if first is None:
            first = stamp
        last = stamp
        previous = stamp

    leading_missing = trailing_missing = 0
    expected_count = None
    if expected_start is not None and expected_end is not None and expected_end >= expected_start:
        expected_count = max(0, (expected_end - expected_start) // interval)
        if first is not None:
            leading_missing = max(0, (first - expected_start) // interval)
            trailing_missing = max(0, (expected_end - last - interval) // interval)
        else:
            leading_missing = expected_count
    missing = interior_missing + leading_missing + trailing_missing
    sync_completed = sync_status is None or sync_status == "completed"
    return {
        "documents": count,
        "invalid_ohlcv": invalid,
        "duplicate_timestamps": duplicates,
        "misaligned_timestamps": misaligned,
        "out_of_range_timestamps": out_of_range,
        "missing_candles": missing,
        "interior_missing_candles": interior_missing,
        "leading_missing_candles": leading_missing,
        "trailing_missing_candles": trailing_missing,
        "expected_candles": expected_count,
        "first_timestamp": first,
        "last_timestamp": last,
        "input_order_chronological": chronological_order,
        "sync_status": sync_status,
        "sync_completed": sync_completed,
        "ok": count > 0 and chronological_order and sync_completed
        and not any((invalid, duplicates, misaligned, out_of_range, missing)),
    }


def validate_historical_database() -> dict[str, Any]:
    """Read and validate every configured market/timeframe collection slice."""
    uri = os.getenv("MONGODB_URI")
    if not uri:
        raise RuntimeError("MONGODB_URI is not configured")
    client = MongoClient(
        uri, serverSelectionTimeoutMS=8000, connectTimeoutMS=8000,
        appname="CRT-TBS-HistoricalIntegrity-ReadOnly",
    )
    try:
        client.admin.command("ping")
        db = client[os.getenv("MONGODB_DATABASE", "crt_tbs")]
        candles = db["candles"]
        sync = db["historical_sync"]
        results = []
        for symbol in SYMBOLS:
            for resolution, interval in TIMEFRAMES.items():
                state = sync.find_one({"_id": f"{symbol}:{resolution}"}) or {}
                expected_start = state.get("requested_start")
                expected_end = state.get("requested_end")
                cursor = candles.find(
                    {"symbol": symbol, "resolution": resolution}, PROJECTION
                ).sort("time", 1).batch_size(2000)
                report = analyze_candles(
                    list(cursor), interval,
                    int(expected_start) if expected_start is not None else None,
                    int(expected_end) if expected_end is not None else None,
                    state.get("status", "missing"),
                )
                report.update({
                    "symbol": symbol,
                    "resolution": resolution,
                })
                results.append(report)

        passed = sum(1 for item in results if item["ok"])
        return {
            "status": "passed" if passed == len(results) else "issues_found",
            "checked_datasets": len(results),
            "datasets_passed": passed,
            "datasets_failed": len(results) - passed,
            "total_documents_scanned": sum(item["documents"] for item in results),
            "total_invalid_ohlcv": sum(item["invalid_ohlcv"] for item in results),
            "total_duplicates": sum(item["duplicate_timestamps"] for item in results),
            "total_missing_candles": sum(item["missing_candles"] for item in results),
            "results": results,
            "mode": "read-only",
            "trading_enabled": False,
            "note": "This endpoint only reads MongoDB. It does not repair, delete, insert, or update candles.",
        }
    finally:
        client.close()
