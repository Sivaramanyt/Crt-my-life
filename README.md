# CRT-TBS — Phase 1B Market Data Validator

A small, read-only FastAPI service for validating public Delta Exchange India product and candle data.

## Safety
- Public market-data endpoints only.
- No API keys are needed.
- No order placement, modification, or cancellation code exists.
- Trading is disabled.

## Run on Koyeb
1. Connect this GitHub repository to a Koyeb Web Service.
2. Select the Python build/runtime if prompted.
3. Build command: `pip install -r requirements.txt`
4. Run command: `uvicorn main:app --host 0.0.0.0 --port 8000`
5. Deploy.

## Endpoints
- `/` — service status
- `/health` — health check
- `/validate-market-data` — checks product metadata and 15-minute / 4-hour candles for XRPUSD, SUIUSD, TRXUSD, ADAUSD, LINKUSD, XAUTUSD, and BTCUSD.

The validator sorts candles oldest-to-newest, excludes candles whose full interval has not elapsed, checks OHLCV consistency, duplicate timestamps, and gaps between returned candles.

## Important
A detected gap is reported as a warning for inspection. Do not start strategy backtesting until the data-quality results have been reviewed.
