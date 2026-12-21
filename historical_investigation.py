"""Read-only investigation of missing historical candles and exchange availability."""
from __future__ import annotations

import os
from typing import Any

import requests
from pymongo import MongoClient

BASE_URL = "https://api.india.delta.exchange"
HTTP_TIMEOUT = 15
MAX_PROBE_WINDOWS = 3
PROBE_CHUNK_SECONDS = 14 * 86_400


def find_missing_timestamps(
    documents: list[dict[str, Any]], expected_start: int, expected_end: int, interval: int
) -> list[int]:
    """Return absent candle-start timestamps in the expected half-open interval."""
    present = {
        int(doc["time"]) for doc in documents
        if doc.get("time") is not None
        and expected_start <= int(doc["time"]) < expected_end
        and int(doc["time"]) % interval == 0
    }
    return [
        stamp for stamp in range(expected_start, expected_end, interval)
        if stamp not in present
    ]


def group_timestamps(timestamps: list[int], interval: int) -> list[dict[str, int]]:
    """Compress sorted missing timestamps into inclusive-start/exclusive-end ranges."""
    if not timestamps:
        return []
    ordered = sorted(set(timestamps))
    ranges = []
    start = previous = ordered[0]
    for stamp in ordered[1:]:
        if stamp != previous + interval:
            ranges.append({"start": start, "end": previous + interval, "missing_candles": (previous - start) // interval + 1})
            start = stamp
        previous = stamp
    ranges.append({"start": start, "end": previous + interval, "missing_candles": (previous - start) // interval + 1})
    return ranges


def build_probe_windows(
    ranges: list[dict[str, int]], interval: int, sample_only: bool = False
) -> list[dict[str, int]]:
    """Create bounded exchange-query windows; large historical gaps are sampled."""
    windows = []
    for gap in ranges:
        start, end = gap["start"], gap["end"]
        if not sample_only:
            cursor = start
            while cursor < end:
                window_end = min(cursor + PROBE_CHUNK_SECONDS, end)
                windows.append({"start": cursor, "end": window_end})
                cursor = window_end
        else:
            span = min(PROBE_CHUNK_SECONDS, end - start)
            candidates = [start, max(start, start + (end - start - span) // 2), max(start, end - span)]
            for candidate in candidates:
                window = {"start": candidate, "end": min(candidate + span, end)}
                if window not in windows:
                    windows.append(window)
    if sample_only:
        return windows[:MAX_PROBE_WINDOWS]
    return windows


def probe_delta_window(
    symbol: str, resolution: str, window: dict[str, int], interval: int
) -> dict[str, Any]:
    """Ask Delta for a bounded historical window without changing local storage."""
    try:
        response = requests.get(
            f"{BASE_URL}/v2/history/candles",
            params={
                "resolution": resolution, "symbol": symbol,
                "start": window["start"], "end": window["end"],
            },
            timeout=HTTP_TIMEOUT,
            headers={"Accept": "application/json", "User-Agent": "CRT-TBS-GapInvestigation/0.1"},
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or payload.get("success") is not True:
            raise ValueError("Delta returned an unsuccessful candle response")
        rows = payload.get("result")
        if not isinstance(rows, list):
            raise ValueError("Delta response did not contain a candle list")
        returned = sorted({
            int(row["time"]) for row in rows
            if isinstance(row, dict) and row.get("time") is not None
            and int(row["time"]) % interval == 0
            and window["start"] <= int(row["time"]) < window["end"]
        })
        return {
            **window, "status": "responded",
            "returned_candle_count": len(returned),
            "returned_timestamps": returned,
            "missing_timestamps_returned": returned,
        }
    except Exception as exc:
        return {
            **window, "status": "request_failed",
            "error": f"{type(exc).__name__}: {exc}",
        }


def investigate_historical_gaps() -> dict[str, Any]:
    """Inspect MongoDB gaps and probe Delta; never write to MongoDB."""
    uri = os.getenv("MONGODB_URI")
    if not uri:
        raise RuntimeError("MONGODB_URI is not configured")
    from historical_validation import SYMBOLS, TIMEFRAMES, PROJECTION

    client = MongoClient(
        uri, serverSelectionTimeoutMS=8000, connectTimeoutMS=8000,
        appname="CRT-TBS-GapInvestigation-ReadOnly",
    )
    try:
        client.admin.command("ping")
        db = client[os.getenv("MONGODB_DATABASE", "crt_tbs")]
        results = []
        for symbol in SYMBOLS:
            for resolution, interval in TIMEFRAMES.items():
                state = db["historical_sync"].find_one({"_id": f"{symbol}:{resolution}"}) or {}
                start, end = state.get("requested_start"), state.get("requested_end")
                base = {
                    "symbol": symbol, "resolution": resolution,
                    "sync_status": state.get("status", "missing"),
                    "missing_timestamps": [], "missing_ranges": [],
                    "exchange_probes": [],
                }
                if start is None or end is None:
                    base["investigation_status"] = "missing_sync_range"
                    results.append(base)
                    continue
                start, end = int(start), int(end)
                docs = list(db["candles"].find(
                    {"symbol": symbol, "resolution": resolution}, PROJECTION
                ).sort("time", 1).batch_size(2000))
                missing = find_missing_timestamps(docs, start, end, interval)
                ranges = group_timestamps(missing, interval)
                base.update({
                    "requested_start": start, "requested_end": end,
                    "stored_documents": len(docs),
                    "missing_candle_count": len(missing),
                    "missing_ranges": ranges,
                })
                # XRPUSD is reported first by SYMBOLS. For ordinary crypto pairs,
                # expose exact missing starts and probe every bounded missing range.
                if symbol != "XAUTUSD":
                    base["missing_timestamps"] = missing
                    windows = build_probe_windows(ranges, interval)
                else:
                    # Gold is data-only: compress its large leading gap and sample
                    # at most three 14-day windows to limit exchange API load.
                    windows = build_probe_windows(ranges, interval, sample_only=True)
                    base["missing_timestamps_omitted"] = True
                    base["exchange_probe_policy"] = "up to 3 representative windows; not a full-range availability assertion"
                probes = [
                    probe_delta_window(symbol, resolution, window, interval)
                    for window in windows
                ]
                base["exchange_probes"] = probes
                successful = [p for p in probes if p["status"] == "responded"]
                returned = sum(p.get("returned_candle_count", 0) for p in successful)
                base["exchange_returned_candles_in_probes"] = returned
                if not probes:
                    classification = "no_missing_candles"
                elif not successful:
                    classification = "inconclusive_api_errors"
                elif returned:
                    classification = "exchange_returned_candles_for_missing_windows"
                else:
                    classification = "exchange_returned_no_candles_for_probed_windows_inconclusive"
                base["availability_assessment"] = classification
                base["investigation_status"] = "completed"
                results.append(base)

        return {
            "status": "completed",
            "checked_datasets": len(results),
            "total_missing_candles": sum(item.get("missing_candle_count", 0) for item in results),
            "results": results,
            "mode": "read-only",
            "trading_enabled": False,
            "note": "Exchange responses are evidence only. An empty response does not prove a market never had data. No candles were inserted, updated, or deleted. XAUTUSD is investigated as data only and is not enabled for trading or backtesting.",
        }
    finally:
        client.close()
