# CRT-TBS — Read-only Market Data Validator and Strategy Engine

This repository currently contains:
- A read-only FastAPI service for validating public Delta Exchange India product and candle data.
- Pure Python CRT-TBS strategy calculations and unit tests.
- The approved strategy baseline in `STRATEGY_RULES.md`.

## Safety
- Public market-data endpoints only.
- No exchange API keys are required for the validator.
- No order placement, modification, or cancellation code exists.
- Live trading is disabled. Strategy code is for research and backtesting only.

## Deploy on Koyeb with Buildpack
1. Connect this GitHub repository to a Koyeb Web Service.
2. Select **Buildpack**.
3. Leave the custom **Build command empty** so Koyeb detects Python and installs `requirements.txt`.
4. Set the **Run command** to:
   `uvicorn main:app --host 0.0.0.0 --port 8000`
5. Deploy.

## API endpoints
- `/` — service status
- `/health` — health check
- `/validate-market-data` — checks product metadata and 15-minute / 4-hour candles for XRPUSD, SUIUSD, TRXUSD, ADAUSD, LINKUSD, XAUTUSD, and BTCUSD.

## Strategy engine
- `strategy_engine.py` contains pure calculations for CRT candle shape, FVGs, pivots, displacement, TBS, CISD, stop/target levels, risk sizing, pending-order expiry, and SMT flags.
- `tests/test_strategy_engine.py` contains standard-library unit tests.
- `STRATEGY_RULES.md` records the approved strategy rules and implementation details that still need decisions.
- GitHub Actions workflow: `.github/workflows/strategy-tests.yml`.

## Important limitations
- The validator currently checks a short recent sample. It does not download a 12-month history yet.
- OB mitigation zone bounds and conservative limit-order fill assumptions still need to be finalized.
- Product contract-value conversion and fee calculations must be verified before interpreting backtest P&L.
- This project must remain read-only until the strategy engine and backtester are independently validated.
