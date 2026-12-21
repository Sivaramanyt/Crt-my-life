"""Resumable, read-only historical candle ingestion for Delta Exchange India."""
from __future__ import annotations

import math
import os
import threading
import time
from datetime import datetime, timezone
from typing import Any, Iterable

import requests
from pymongo import MongoClient, ReplaceOne

BASE_URL = "https://api.india.delta.exchange"
SYMBOLS = ("XRPUSD", "SUIUSD", "TRXUSD", "ADAUSD", "LINKUSD", "XAUTUSD", "BTCUSD")
TIMEFRAMES = {"15m": 900, "4h": 14_400}
HISTORY_DAYS = 365
CHUNK_DAYS = 14
HTTP_TIMEOUT = 20
_sync_lock = threading.Lock()


def iter_time_windows(start: int, end: int, chunk_seconds: int = CHUNK_DAYS * 86_400):
    """Yield non-overlapping [start, end) request windows."""
    cursor = int(start)
    while cursor < end:
        next_cursor = min(cursor + chunk_seconds, int(end))
        yield cursor, next_cursor
        cursor = next_cursor


def parse_candles(
    rows: Iterable[dict[str, Any]], symbol: str, resolution: str, now: int
) -> tuple[list[dict[str, Any]], int]:
    """Validate rows, keep fully closed candles, and deduplicate by timestamp."""
    interval = TIMEFRAMES[resolution]
    unique: dict[int, dict[str, Any]] = {}
    invalid = 0
    for row in rows:
        try:
            stamp = int(row["time"])
            values = {
                key: float(row[key])
                for key in ("open", "high", "low", "close", "volume")
            }
            if not all(math.isfinite(value) for value in values.values()):
                raise ValueError("non-finite OHLCV")
            o, h, low, close, volume = (
                values["open"], values["high"], values["low"],
                values["close"], values["volume"]
            )
            if low > min(o, close) or h < max(o, close) or low > h or volume < 0:
                raise ValueError("invalid OHLCV relationship")
            if stamp + interval > now:
                continue
            unique[stamp] = {
                "symbol": symbol,
                "resolution": resolution,
                "time": stamp,
                **values,
            }
        except (KeyError, TypeError, ValueError, OverflowError):
            invalid += 1
    return [unique[key] for key in sorted(unique)], invalid


def _mongo():
    uri = os.getenv("MONGODB_URI")
    if not uri:
        raise RuntimeError("MONGODB_URI is not configured")
    client = MongoClient(
        uri,
        serverSelectionTimeoutMS=8000,
        connectTimeoutMS=8000,
        appname="CRT-TBS-HistoricalData-ReadOnly",
    )
    client.admin.command("ping")
    database = client[os.getenv("MONGODB_DATABASE", "crt_tbs")]
    return client, database


def run_historical_sync() -> None:
    """Download 12 months for all configured markets/timeframes, resuming checkpoints."""
    client = None
    try:
        client, db = _mongo()
        candles = db["candles"]
        state = db["historical_sync"]
        candles.create_index(
            [("symbol", 1), ("resolution", 1), ("time", 1)],
            unique=True,
            name="uniq_market_timeframe_candle",
        )
        now = int(time.time())
        totals = {"saved": 0, "invalid": 0, "requests": 0}
        for symbol in SYMBOLS:
            for resolution, interval in TIMEFRAMES.items():
                end = (now // interval) * interval
                start = ((end - HISTORY_DAYS * 86_400) // interval) * interval
                key = f"{symbol}:{resolution}"
                checkpoint = state.find_one({"_id": key}) or {}
                if checkpoint.get("status") == "completed":
                    continue
                cursor = int(checkpoint.get("next_start", start))
                symbol_saved = 0
                symbol_invalid = 0
                state.update_one(
                    {"_id": key},
                    {"$set": {
                        "symbol": symbol, "resolution": resolution,
                        "status": "in_progress", "requested_start": start,
                        "requested_end": end, "updated_at": datetime.now(timezone.utc),
                    }, "$setOnInsert": {"candles_saved": 0, "invalid_rows": 0}},
                    upsert=True,
                )
                try:
                    for window_start, window_end in iter_time_windows(cursor, end):
                        response = requests.get(
                            f"{BASE_URL}/v2/history/candles",
                            params={
                                "resolution": resolution, "symbol": symbol,
                                "start": window_start, "end": window_end,
                            },
                            timeout=HTTP_TIMEOUT,
                            headers={
                                "Accept": "application/json",
                                "User-Agent": "CRT-TBS-HistoricalData/0.1",
                            },
                        )
                        response.raise_for_status()
                        payload = response.json()
                        if not isinstance(payload, dict) or payload.get("success") is not True:
                            raise ValueError("Delta returned an unsuccessful candle response")
                        raw = payload.get("result")
                        if not isinstance(raw, list):
                            raise ValueError("Delta candle response did not contain a result list")
                        parsed, invalid = parse_candles(raw, symbol, resolution, now)
                        if parsed:
                            candles.bulk_write(
                                [ReplaceOne(
                                    {"symbol": item["symbol"], "resolution": item["resolution"], "time": item["time"]},
                                    item, upsert=True,
                                ) for item in parsed],
                                ordered=False,
                            )
                        symbol_saved += len(parsed)
                        symbol_invalid += invalid
                        totals["saved"] += len(parsed)
                        totals["invalid"] += invalid
                        totals["requests"] += 1
                        state.update_one(
                            {"_id": key},
                            {"$set": {
                                "next_start": window_end,
                                "candles_saved": int(checkpoint.get("candles_saved", 0)) + symbol_saved,
                                "invalid_rows": int(checkpoint.get("invalid_rows", 0)) + symbol_invalid,
                                "last_chunk_candles": len(parsed),
                                "updated_at": datetime.now(timezone.utc),
                            }},
                        )
                        time.sleep(0.15)
                    state.update_one(
                        {"_id": key},
                        {"$set": {
                            "status": "completed", "next_start": end,
                            "completed_at": datetime.now(timezone.utc),
                            "updated_at": datetime.now(timezone.utc),
                        }},
                    )
                except Exception as exc:
                    state.update_one(
                        {"_id": key},
                        {"$set": {
                            "status": "failed",
                            "error": f"{type(exc).__name__}: historical download failed; retry will resume from the last saved chunk",
                            "updated_at": datetime.now(timezone.utc),
                        }},
                    )
                    raise
        db["historical_sync_runs"].insert_one({
            "status": "completed",
            "completed_at": datetime.now(timezone.utc),
            **totals,
        })
    except Exception:
        if client is not None:
            try:
                db["historical_sync_runs"].insert_one({
                    "status": "failed",
                    "completed_at": datetime.now(timezone.utc),
                })
            except Exception:
                pass
    finally:
        if client is not None:
            client.close()
        _sync_lock.release()


def start_historical_sync() -> bool:
    """Acquire a process-local lock before scheduling a background sync."""
    if not _sync_lock.acquire(blocking=False):
        return False
    return True


def historical_sync_status() -> dict[str, Any]:
    client, db = _mongo()
    try:
        states = list(db["historical_sync"].find(
            {}, {"_id": 1, "symbol": 1, "resolution": 1, "status": 1,
                 "requested_start": 1, "requested_end": 1, "next_start": 1,
                 "candles_saved": 1, "invalid_rows": 1, "error": 1,
                 "updated_at": 1, "completed_at": 1}
        ).sort("_id", 1))
        for item in states:
            item["id"] = item.pop("_id")
            for field in ("updated_at", "completed_at"):
                if item.get(field):
                    item[field] = item[field].isoformat()
        total = db["candles"].estimated_document_count()
        completed = sum(1 for item in states if item.get("status") == "completed")
        statuses = {item.get("status") for item in states}
        overall_status = (
            "completed" if completed == len(SYMBOLS) * len(TIMEFRAMES)
            else "in_progress" if "in_progress" in statuses
            else "failed" if "failed" in statuses
            else "not_started"
        )
        return {
            "status": overall_status,
            "markets_timeframes_completed": completed,
            "markets_timeframes_total": len(SYMBOLS) * len(TIMEFRAMES),
            "stored_candle_documents": total,
            "items": states,
            "mode": "read-only",
            "trading_enabled": False,
        }
    finally:
        client.close()
