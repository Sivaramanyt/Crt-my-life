"""Read-only market-data validator for the CRT-TBS project.

This service only reads public Delta Exchange India endpoints.
It does not create, amend, or cancel orders.
"""
from __future__ import annotations

import os
import secrets
import time
from dataclasses import asdict
from typing import Any
from threading import Lock, Thread

import requests
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from historical_data import historical_sync_status, run_historical_sync, start_historical_sync
from historical_validation import validate_historical_database
from historical_investigation import investigate_historical_gaps
from backtest_engine import xrpusd_backtest_readiness
from historical_gap_repair import repair_historical_gaps
from delta_product_specs import fetch_delta_product_snapshot
from backtest_database import run_mongodb_portfolio_diagnostic
from backtest_reporting import summarize_costed_portfolio_trades
from signal_monitor import scan_forward_signals

# Keep the public request path fast: scans run off-thread and the latest result
# is served from memory. A cold instance returns a clear "scanning" response.
_FORWARD_CACHE_TTL_SECONDS = 60
_forward_cache_lock = Lock()
_forward_cache: dict[str, Any] | None = None
_forward_cache_updated_at: float | None = None
_forward_scan_running = False
_forward_scan_last_error: str | None = None


def _refresh_forward_cache() -> None:
    global _forward_cache, _forward_cache_updated_at
    global _forward_scan_running, _forward_scan_last_error
    try:
        result = scan_forward_signals()
        with _forward_cache_lock:
            _forward_cache = result
            _forward_cache_updated_at = time.time()
            _forward_scan_last_error = None
    except Exception as exc:
        with _forward_cache_lock:
            _forward_scan_last_error = f"{type(exc).__name__}: {str(exc)[:240]}"
    finally:
        with _forward_cache_lock:
            _forward_scan_running = False


def _start_forward_refresh_if_needed() -> None:
    global _forward_scan_running
    with _forward_cache_lock:
        if _forward_scan_running:
            return
        _forward_scan_running = True
    Thread(target=_refresh_forward_cache, name="crt-forward-scan", daemon=True).start()


def get_cached_forward_signals() -> dict[str, Any]:
    now = time.time()
    with _forward_cache_lock:
        cached = _forward_cache
        updated_at = _forward_cache_updated_at
        running = _forward_scan_running
        last_error = _forward_scan_last_error

    age = max(0, int(now - updated_at)) if updated_at is not None else None
    if cached is None or age is None or age >= _FORWARD_CACHE_TTL_SECONDS:
        _start_forward_refresh_if_needed()

    if cached is None:
        return {
            "status": "scanning",
            "checked_at_unix": int(now),
            "mode": "read-only-forward-signal-monitor",
            "trading_enabled": False,
            "live_order_placement_enabled": False,
            "historical_performance_claim_allowed": False,
            "markets": ["XRPUSD", "SUIUSD", "TRXUSD", "ADAUSD", "LINKUSD"],
            "excluded_markets": ["XAUTUSD"],
            "signal_count": 0,
            "signals": [],
            "market_summaries": [],
            "market_errors": [],
            "scan_in_progress": True,
            "cache_age_seconds": None,
            "scan_error": last_error,
            "note": "The first forward scan is running in the background. Refresh shortly for results; no orders are placed.",
        }

    response = dict(cached)
    response["scan_in_progress"] = running or (age is not None and age >= _FORWARD_CACHE_TTL_SECONDS)
    response["cache_age_seconds"] = age
    response["scan_error"] = last_error
    return response

BASE_URL = "https://api.india.delta.exchange"
SYMBOLS = ("XRPUSD", "SUIUSD", "TRXUSD", "ADAUSD", "LINKUSD", "XAUTUSD", "BTCUSD")
TIMEFRAMES = {"15m": 900, "4h": 14_400}
HTTP_TIMEOUT = 15

app = FastAPI(
    title="CRT-TBS Market Data Validator",
    version="0.1.0",
    description="Read-only public market-data checks. No trading endpoints are implemented.",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["Accept"],
)


def get_json(path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    response = requests.get(
        f"{BASE_URL}{path}",
        params=params,
        timeout=HTTP_TIMEOUT,
        headers={"Accept": "application/json", "User-Agent": "CRT-TBS-MarketDataValidator/0.1"},
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError("Exchange returned a non-object JSON response")
    if payload.get("success") is not True:
        raise ValueError(f"Exchange response success flag was not true: {payload}")
    return payload


def validate_product(symbol: str) -> dict[str, Any]:
    try:
        payload = get_json(f"/v2/products/{symbol}")
        product = payload.get("result")
        if not isinstance(product, dict):
            raise ValueError("Missing product result object")
        return {
            "ok": True,
            "symbol": product.get("symbol"),
            "product_id": product.get("id"),
            "state": product.get("state"),
            "trading_status": product.get("trading_status"),
            "contract_type": product.get("contract_type"),
            "tick_size": product.get("tick_size"),
            "maker_commission_rate": product.get("maker_commission_rate"),
            "taker_commission_rate": product.get("taker_commission_rate"),
            "warnings": [
                "Product is not marked operational"
            ] if product.get("trading_status") != "operational" else [],
        }
    except Exception as exc:
        return {"ok": False, "symbol": symbol, "error": str(exc)}


def validate_candles(symbol: str, resolution: str, interval_seconds: int) -> dict[str, Any]:
    now = int(time.time())
    # Request a useful sample while staying well below common candle-count limits.
    lookback = 2 * 24 * 3600 if resolution == "15m" else 14 * 24 * 3600
    start = now - lookback
    try:
        payload = get_json(
            "/v2/history/candles",
            params={
                "resolution": resolution,
                "symbol": symbol,
                "start": start,
                "end": now,
            },
        )
        raw = payload.get("result")
        if not isinstance(raw, list):
            raise ValueError("Missing candle result array")

        parsed: list[dict[str, Any]] = []
        invalid_rows = 0
        for row in raw:
            try:
                stamp = int(row["time"])
                o, h, low, c, volume = (
                    float(row["open"]),
                    float(row["high"]),
                    float(row["low"]),
                    float(row["close"]),
                    float(row["volume"]),
                )
                if not all(map(lambda x: x == x and abs(x) != float("inf"), (o, h, low, c, volume))):
                    raise ValueError("Non-finite OHLCV value")
                if low > min(o, c) or h < max(o, c) or low > h or volume < 0:
                    raise ValueError("Invalid OHLCV relationships")
                parsed.append({"time": stamp, "open": o, "high": h, "low": low, "close": c, "volume": volume})
            except (KeyError, TypeError, ValueError, OverflowError):
                invalid_rows += 1

        # Delta timestamps represent candle start times. A candle is usable only
        # after its full interval has elapsed.
        closed = [c for c in parsed if c["time"] + interval_seconds <= now]
        closed.sort(key=lambda c: c["time"])

        timestamps = [c["time"] for c in closed]
        duplicate_count = len(timestamps) - len(set(timestamps))
        unique_times = sorted(set(timestamps))
        gap_count = sum(
            1 for left, right in zip(unique_times, unique_times[1:])
            if right - left > interval_seconds
        )
        latest_age = now - (unique_times[-1] + interval_seconds) if unique_times else None

        warnings = []
        if invalid_rows:
            warnings.append(f"{invalid_rows} malformed candle row(s) ignored")
        if duplicate_count:
            warnings.append(f"{duplicate_count} duplicate timestamp(s) found")
        if gap_count:
            warnings.append(f"{gap_count} interval gap(s) found; inspect before backtesting")
        if not closed:
            warnings.append("No fully closed candles returned")

        ok = bool(closed) and invalid_rows == 0 and duplicate_count == 0
        return {
            "ok": ok,
            "symbol": symbol,
            "resolution": resolution,
            "raw_rows": len(raw),
            "valid_rows": len(parsed),
            "closed_rows": len(closed),
            "invalid_rows": invalid_rows,
            "duplicate_timestamps": duplicate_count,
            "gaps_between_candles": gap_count,
            "oldest_closed_candle_time": unique_times[0] if unique_times else None,
            "latest_closed_candle_time": unique_times[-1] if unique_times else None,
            "latest_closed_candle_age_seconds": latest_age,
            "sorted_oldest_to_newest": timestamps == sorted(timestamps),
            "warnings": warnings,
        }
    except Exception as exc:
        return {
            "ok": False,
            "symbol": symbol,
            "resolution": resolution,
            "error": str(exc),
        }


@app.api_route("/", methods=["GET", "HEAD"])
def root() -> dict[str, str]:
    return {
        "service": "CRT-TBS Market Data Validator",
        "status": "running",
        "mode": "read-only",
        "trading": "disabled",
    }


@app.api_route("/health", methods=["GET", "HEAD"])
def health() -> dict[str, str]:
    return {"status": "healthy", "mode": "read-only", "trading": "disabled"}


@app.get("/health/database")
def database_health() -> dict[str, Any]:
    """Check MongoDB connectivity without exposing credentials or stored data."""
    mongo_uri = os.getenv("MONGODB_URI")
    if not mongo_uri:
        return {
            "status": "not_configured",
            "configured": False,
            "mode": "read-only",
            "trading_enabled": False,
        }

    try:
        from pymongo import MongoClient

        client = MongoClient(
            mongo_uri,
            serverSelectionTimeoutMS=5000,
            connectTimeoutMS=5000,
            appname="CRT-TBS-ReadOnly-HealthCheck",
        )
        client.admin.command("ping")
        database_name = os.getenv("MONGODB_DATABASE", "crt_tbs")
        client.close()
        return {
            "status": "connected",
            "configured": True,
            "database": database_name,
            "mode": "read-only",
            "trading_enabled": False,
        }
    except Exception:
        return {
            "status": "connection_failed",
            "configured": True,
            "message": "MongoDB ping failed. Check the Koyeb MONGODB_URI and Atlas network access.",
            "mode": "read-only",
            "trading_enabled": False,
        }


@app.get("/historical-data/status")
def get_historical_data_status() -> dict[str, Any]:
    """Return candle-download progress without exposing database credentials."""
    try:
        return historical_sync_status()
    except Exception:
        raise HTTPException(status_code=503, detail="Could not read historical-data status")


@app.post("/historical-data/start")
def start_historical_data_download(
    background_tasks: BackgroundTasks,
    x_sync_token: str | None = Header(default=None, alias="X-Sync-Token"),
) -> dict[str, Any]:
    """Start or resume the protected 12-month, read-only candle download."""
    expected_token = os.getenv("HISTORICAL_SYNC_TOKEN")
    if not expected_token:
        raise HTTPException(status_code=503, detail="Historical sync token is not configured")
    if not x_sync_token or not secrets.compare_digest(x_sync_token, expected_token):
        raise HTTPException(status_code=403, detail="Invalid sync token")
    if not start_historical_sync():
        raise HTTPException(status_code=409, detail="Historical download is already running")
    background_tasks.add_task(run_historical_sync)
    return {
        "status": "queued",
        "message": "Historical candle download started or will resume from its last saved checkpoint.",
        "markets": 7,
        "timeframes": ["15m", "4h"],
        "history_days": 365,
        "mode": "read-only",
        "trading_enabled": False,
    }


@app.get("/validate-market-data")
def validate_market_data() -> dict[str, Any]:
    results = []
    for symbol in SYMBOLS:
        product = validate_product(symbol)
        candles = {
            resolution: validate_candles(symbol, resolution, seconds)
            for resolution, seconds in TIMEFRAMES.items()
        }
        results.append({"symbol": symbol, "product": product, "candles": candles})

    product_passes = sum(1 for item in results if item["product"]["ok"])
    candle_checks = [check for item in results for check in item["candles"].values()]
    candle_passes = sum(1 for check in candle_checks if check["ok"])
    return {
        "checked_at_unix": int(time.time()),
        "mode": "read-only",
        "trading_enabled": False,
        "summary": {
            "products_passed": product_passes,
            "products_total": len(SYMBOLS),
            "candle_checks_passed": candle_passes,
            "candle_checks_total": len(SYMBOLS) * len(TIMEFRAMES),
        },
        "results": results,
        "note": "A successful API response is not proof that all candles are gap-free. Review warnings before backtesting.",
    }


@app.get("/validate-historical-data")
def validate_stored_historical_data() -> dict[str, Any]:
    """Validate all stored 12-month candles in MongoDB without changing them."""
    try:
        return validate_historical_database()
    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Historical database validation failed. Check MongoDB connectivity and server logs.",
        )



@app.get("/investigate-historical-gaps")
def investigate_stored_historical_gaps() -> dict[str, Any]:
    """Identify missing candle timestamps and probe Delta in read-only mode."""
    try:
        return investigate_historical_gaps()
    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Historical gap investigation failed. Check MongoDB connectivity and server logs.",
        )




@app.get("/signals/forward")
def get_forward_signals() -> dict[str, Any]:
    """Return cached read-only signals immediately and refresh in the background."""
    return get_cached_forward_signals()


@app.get("/backtest/xrpusd/readiness")
def get_xrpusd_backtest_readiness() -> dict[str, Any]:
    """Report XRPUSD 12-month candle readiness; this does not run a backtest."""
    try:
        return xrpusd_backtest_readiness()
    except Exception:
        raise HTTPException(
            status_code=503,
            detail="XRPUSD backtest readiness check failed. Check MongoDB connectivity and server logs.",
        )



@app.get("/backtest/portfolio/diagnostic")
def get_historical_portfolio_diagnostic() -> dict[str, Any]:
    """Run an offline gap-safe portfolio diagnostic over stored approved markets."""
    try:
        result = run_mongodb_portfolio_diagnostic()
        trades = [asdict(trade) for trade in result.portfolio.trades]
        return {
            "status": "complete_history" if result.full_history_complete else "partial_history_diagnostic",
            "mode": result.mode,
            "trading_enabled": False,
            "full_history_complete": result.full_history_complete,
            "markets": [
                {
                    "symbol": item.symbol,
                    "four_hour": item.four_hour,
                    "fifteen_minute": item.fifteen_minute,
                    "detected_setup_count": item.detected_setup_count,
                }
                for item in result.diagnostics
            ],
            "product_metadata": {
                "retrieved_at_utc": result.product_snapshot_at_utc,
                "source_url": result.product_source_url,
                "missing_symbols": list(result.missing_product_specs),
                "unsupported_usd_cost_symbols": list(result.unsupported_product_specs),
                "error": result.product_metadata_error,
            },
            "portfolio": {
                "trade_count": len(trades),
                "trades": trades,
                "rejected_setups": list(result.portfolio.rejected_setups),
                "expired_orders": result.portfolio.expired_orders,
                "unfilled_orders": result.portfolio.unfilled_orders,
                "open_trade": result.portfolio.open_trade,
                "total_gross_r": sum(trade["gross_r"] for trade in trades),
                "costs_applied": False,
            },
            "costed_slippage_scenarios": {
                label: {
                    **summarize_costed_portfolio_trades(scenario.trades, 1000.0),
                    "mode": scenario.mode,
                    "trades": [asdict(trade) for trade in scenario.trades],
                    "rejected_setups": list(scenario.rejected_setups),
                    "open_trade": scenario.open_trade,
                }
                for label, scenario in (result.costed_scenarios or {}).items()
            },
            "risk_slippage_sensitivity": {
                label: summarize_costed_portfolio_trades(scenario.trades, 1000.0)
                for label, scenario in (result.parameter_sensitivity or {}).items()
            },
            "note": (
                "The portfolio table is gross price-based R. Costed scenarios are shown only "
                "when every market with a candidate has verified live Delta product metadata. "
                "Costed scenarios use whole-contract sizing, taker-default fees plus GST, and "
                "adverse exit-only slippage. Missing candles are not fabricated; even costed "
                "results remain partial diagnostics until all 12-month market/timeframe ranges "
                "are complete. This is not a live trading endpoint."
            ),
        }
    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Historical portfolio diagnostic failed. Check MongoDB and stored candle integrity.",
        )

@app.get("/backtest/delta-products")
def get_backtest_delta_product_specs() -> dict[str, Any]:
    """Return a fresh read-only product-spec snapshot for approved backtest markets."""
    try:
        snapshot = fetch_delta_product_snapshot()
        return {
            "retrieved_at_utc": snapshot.retrieved_at_utc,
            "source_url": snapshot.source_url,
            "mode": "read-only-product-metadata",
            "trading_enabled": False,
            "specs": {
                symbol: {
                    "product_id": spec.product_id,
                    "contract_type": spec.contract_type,
                    "notional_type": spec.notional_type,
                    "contract_value": str(spec.contract_value),
                    "contract_unit_currency": spec.contract_unit_currency,
                    "tick_size": str(spec.tick_size),
                    "maker_commission_rate": str(spec.maker_commission_rate),
                    "taker_commission_rate": str(spec.taker_commission_rate),
                    "position_size_limit": spec.position_size_limit,
                    "quoting_asset": spec.quoting_asset,
                    "underlying_asset": spec.underlying_asset,
                    "settling_asset": spec.settling_asset,
                    "usd_cost_model_supported": spec.usd_cost_model_supported,
                }
                for symbol, spec in sorted(snapshot.specs.items())
            },
            "missing_symbols": list(snapshot.missing_symbols),
            "note": "Missing or unsupported product metadata blocks contract sizing and USD P&L for that market.",
        }
    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Could not retrieve or validate Delta product specifications.",
        )

@app.post("/historical-data/repair-gaps")
def repair_stored_historical_gaps(
    x_sync_token: str | None = Header(default=None, alias="X-Sync-Token"),
) -> dict[str, Any]:
    """Explicitly recover only missing candles returned and validated by Delta."""
    expected_token = os.getenv("HISTORICAL_SYNC_TOKEN")
    if not expected_token:
        raise HTTPException(status_code=503, detail="Historical sync token is not configured")
    if not x_sync_token or not secrets.compare_digest(x_sync_token, expected_token):
        raise HTTPException(status_code=403, detail="Invalid sync token")
    try:
        return repair_historical_gaps()
    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Historical gap recovery failed. Check MongoDB connectivity and server logs.",
        )

