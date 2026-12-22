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
- `/validate-market-data` — checks product metadata and recent 15-minute / 4-hour candles for all configured symbols.
- `/validate-historical-data` — read-only integrity scan of every stored candle across all 14 market/timeframe datasets; reports invalid OHLCV, duplicate/misaligned timestamps, missing intervals, and coverage against sync checkpoints.
- `/health/database` — read-only MongoDB connectivity check.
- `/historical-data/status` — reports 12-month candle-download progress.
- `POST /historical-data/start` — starts or resumes the protected historical download. Requires the `X-Sync-Token` header matching the Koyeb `HISTORICAL_SYNC_TOKEN` environment variable.
- `POST /historical-data/repair-gaps` — explicitly retries known gaps for non-gold markets and inserts only validated, fully closed candles returned by Delta. Requires the same sync token; existing candles are never overwritten and missing values are never interpolated.

## Historical candle storage
- Downloads 365 days of fully closed 15-minute and 4-hour candles for XRPUSD, SUIUSD, TRXUSD, ADAUSD, LINKUSD, XAUTUSD, and BTCUSD.
- Stores validated OHLCV documents in MongoDB collection `candles`, uniquely keyed by symbol, timeframe, and candle timestamp.
- Uses 14-day request windows, idempotent upserts, and MongoDB checkpoints so a failed or interrupted download can resume.
- Start only after setting `MONGODB_URI` and a strong private `HISTORICAL_SYNC_TOKEN` in Koyeb environment variables. Never commit or share either value.
- This downloader only reads public market data; it cannot place or manage exchange orders.

## Strategy engine
- `strategy_engine.py` contains pure calculations for CRT candle shape, FVGs, pivots, displacement, TBS, CISD, stop/target levels, risk sizing, pending-order expiry, and SMT flags.
- `tests/test_strategy_engine.py` contains standard-library unit tests.
- `STRATEGY_RULES.md` records the approved strategy rules and implementation details that still need decisions.
- GitHub Actions workflow: `.github/workflows/strategy-tests.yml`.

## Offline backtest components
- `backtest_replay.py`, `backtest_state_replay.py`, and `gap_safe_strategy_replay.py` validate and replay each contiguous candle segment independently; missing candles are never synthesized.
- `backtest_reporting.py` summarizes externally supplied realized net-R trades, including win rate, profit factor, drawdown, losing streak, per-market results, equity curve, and 0.5% / 1% / 2% risk sensitivity.
- The reporting layer does not invent Delta contract quantity, fees, slippage, or USD P&L. Those require verified product metadata and an execution model before net-R results can be called fee-adjusted.

## Important limitations
- Historical download is resumable and must be started explicitly; verify its completion and candle coverage before backtesting.
- OB mitigation zone bounds and conservative limit-order fill assumptions still need to be finalized.
- Product contract-value conversion and fee calculations must be verified before interpreting backtest P&L.
- This project must remain read-only until the strategy engine and backtester are independently validated.
