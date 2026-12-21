"""Explicit, token-protected recovery of missing historical candles.

Only validated candles returned by Delta are inserted. Existing records are never
replaced, missing values are never interpolated, and XAUTUSD is excluded.
"""
from __future__ import annotations

import os
import time
from typing import Any

import requests
from pymongo import MongoClient

from historical_data import parse_candles
from historical_investigation import group_timestamps, find_missing_timestamps

BASE_URL = "https://api.india.delta.exchange"
HTTP_TIMEOUT = 15
SYMBOLS = ("XRPUSD", "SUIUSD", "TRXUSD", "ADAUSD", "LINKUSD", "BTCUSD")
TIMEFRAMES = {"15m": 900, "4h": 14_400}


def candles_to_recover(
    rows: list[dict[str, Any]], symbol: str, resolution: str,
    expected_timestamps: set[int], now: int,
) -> list[dict[str, Any]]:
    """Keep only valid, closed exchange candles for timestamps known to be missing."""
    parsed, _invalid = parse_candles(rows, symbol, resolution, now)
    return [item for item in parsed if item["time"] in expected_timestamps]


def repair_historical_gaps() -> dict[str, Any]:
    """Probe exact gaps and insert only validated exchange-returned missing candles."""
    uri = os.getenv("MONGODB_URI")
    if not uri:
        raise RuntimeError("MONGODB_URI is not configured")

    client = MongoClient(
        uri, serverSelectionTimeoutMS=8000, connectTimeoutMS=8000,
        appname="CRT-TBS-HistoricalGapRecovery",
    )
    results: list[dict[str, Any]] = []
    try:
        client.admin.command("ping")
        db = client[os.getenv("MONGODB_DATABASE", "crt_tbs")]
        candles = db["candles"]
        sync = db["historical_sync"]
        now = int(time.time())

        for symbol in SYMBOLS:
            for resolution, interval in TIMEFRAMES.items():
                state = sync.find_one({"_id": f"{symbol}:{resolution}"}) or {}
                start, end = state.get("requested_start"), state.get("requested_end")
                item: dict[str, Any] = {
                    "symbol": symbol, "resolution": resolution,
                    "inserted_candles": 0, "probe_windows": 0,
                    "probe_errors": [], "status": "skipped",
                }
                if start is None or end is None or int(end) <= int(start):
                    item["reason"] = "missing_or_invalid_sync_range"
                    results.append(item)
                    continue

                start, end = int(start), int(end)
                docs = list(candles.find(
                    {"symbol": symbol, "resolution": resolution,
                     "time": {"$gte": start, "$lt": end}},
                    {"_id": 0, "time": 1},
                ))
                missing = find_missing_timestamps(docs, start, end, interval)
                if not missing:
                    item.update({"status": "no_gaps", "remaining_missing_candles": 0})
                    results.append(item)
                    continue

                expected = set(missing)
                for gap in group_timestamps(missing, interval):
                    item["probe_windows"] += 1
                    try:
                        response = requests.get(
                            f"{BASE_URL}/v2/history/candles",
                            params={
                                "resolution": resolution, "symbol": symbol,
                                "start": gap["start"], "end": gap["end"],
                            },
                            timeout=HTTP_TIMEOUT,
                            headers={"Accept": "application/json",
                                     "User-Agent": "CRT-TBS-GapRecovery/0.1"},
                        )
                        response.raise_for_status()
                        payload = response.json()
                        if not isinstance(payload, dict) or payload.get("success") is not True:
                            raise ValueError("Delta returned an unsuccessful candle response")
                        rows = payload.get("result")
                        if not isinstance(rows, list):
                            raise ValueError("Delta response did not contain a candle list")
                        recovered = candles_to_recover(
                            rows, symbol, resolution, expected, now
                        )
                        for row in recovered:
                            # $setOnInsert ensures an existing candle is never overwritten.
                            result = candles.update_one(
                                {"symbol": symbol, "resolution": resolution,
                                 "time": row["time"]},
                                {"$setOnInsert": row},
                                upsert=True,
                            )
                            if result.upserted_id is not None:
                                item["inserted_candles"] += 1
                    except Exception as exc:
                        item["probe_errors"].append(
                            f"{gap['start']}-{gap['end']}: {type(exc).__name__}"
                        )

                after_docs = list(candles.find(
                    {"symbol": symbol, "resolution": resolution,
                     "time": {"$gte": start, "$lt": end}},
                    {"_id": 0, "time": 1},
                ))
                remaining = find_missing_timestamps(after_docs, start, end, interval)
                item["remaining_missing_candles"] = len(remaining)
                item["status"] = (
                    "recovered" if not remaining else
                    "partial" if item["inserted_candles"] else
                    "unresolved"
                )
                results.append(item)

        return {
            "status": "completed",
            "results": results,
            "total_inserted_candles": sum(x["inserted_candles"] for x in results),
            "total_remaining_missing_candles": sum(
                x.get("remaining_missing_candles", 0) for x in results
            ),
            "mode": "explicit-write-recovery",
            "trading_enabled": False,
            "note": (
                "Only validated, fully closed candles returned for known missing timestamps "
                "are inserted. Existing candles are never overwritten; no interpolation is "
                "performed. XAUTUSD is excluded. Empty exchange responses leave gaps unchanged."
            ),
        }
    finally:
        client.close()
