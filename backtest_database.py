"""Read-only MongoDB loader for the gap-safe historical portfolio diagnostic."""
from __future__ import annotations

import os
from typing import Any

from pymongo import MongoClient

from backtest_orchestrator import MarketReplayInput, HistoricalPortfolioReplay, run_historical_portfolio_replay
from delta_product_specs import fetch_delta_product_snapshot
from strategy_engine import SYMBOLS

CANDLE_PROJECTION = {
    "_id": 0, "time": 1, "open": 1, "high": 1,
    "low": 1, "close": 1, "volume": 1,
}


def load_market_inputs(database: Any) -> tuple[MarketReplayInput, ...]:
    """Load the five approved symbols and their stored sync range metadata."""
    markets = []
    for symbol in SYMBOLS:
        timeframe_documents = {}
        expected = {}
        for resolution in ("4h", "15m"):
            state = database["historical_sync"].find_one(
                {"_id": f"{symbol}:{resolution}"}
            ) or {}
            documents = list(database["candles"].find(
                {"symbol": symbol, "resolution": resolution},
                CANDLE_PROJECTION,
            ).sort("time", 1).batch_size(2000))
            timeframe_documents[resolution] = documents
            expected[resolution] = (
                state.get("requested_start"), state.get("requested_end")
            )
        four_start, four_end = expected["4h"]
        fifteen_start, fifteen_end = expected["15m"]
        markets.append(MarketReplayInput(
            symbol=symbol,
            four_hour_documents=timeframe_documents["4h"],
            fifteen_minute_documents=timeframe_documents["15m"],
            four_hour_expected_start=int(four_start) if four_start is not None else None,
            four_hour_expected_end=int(four_end) if four_end is not None else None,
            fifteen_minute_expected_start=int(fifteen_start) if fifteen_start is not None else None,
            fifteen_minute_expected_end=int(fifteen_end) if fifteen_end is not None else None,
        ))
    return tuple(markets)


def run_mongodb_portfolio_diagnostic() -> HistoricalPortfolioReplay:
    """Read MongoDB and run the offline gap-safe diagnostic; never write data."""
    uri = os.getenv("MONGODB_URI")
    if not uri:
        raise RuntimeError("MONGODB_URI is not configured")
    client = MongoClient(
        uri,
        serverSelectionTimeoutMS=8000,
        connectTimeoutMS=8000,
        appname="CRT-TBS-PortfolioDiagnostic-ReadOnly",
    )
    try:
        client.admin.command("ping")
        database = client[os.getenv("MONGODB_DATABASE", "crt_tbs")]
        inputs = load_market_inputs(database)
        try:
            snapshot = fetch_delta_product_snapshot()
            return run_historical_portfolio_replay(
                inputs, product_specs=snapshot.specs,
                product_snapshot_at_utc=snapshot.retrieved_at_utc,
                product_source_url=snapshot.source_url,
            )
        except Exception as exc:
            return run_historical_portfolio_replay(
                inputs, product_metadata_error=type(exc).__name__,
            )
    finally:
        client.close()
