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
- `/backtest/delta-products` — fetches a read-only Delta product snapshot for approved strategy markets; returns verified contract and fee fields plus any missing symbols.
- `/backtest/portfolio/diagnostic` — runs the offline gap-safe multi-market portfolio diagnostic over stored 4H/15M candles. It reports missing ranges, detected setups, gross price-based R trades, and—only when verified product specs are available for all candidate markets—costed 0.05% / 0.10% / 0.20% slippage scenarios plus the 0.5% / 1% / 2% risk sensitivity grid.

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

## Vercel research dashboard
- `dashboard/` contains the static read-only research dashboard. The root `vercel.json` builds and publishes it on Vercel.
- The dashboard reads the Koyeb `/health`, XRPUSD readiness, Delta product metadata, and portfolio diagnostic GET endpoints. Set `VITE_API_BASE_URL` in Vercel to override the default Koyeb URL.
- CORS is limited to browser GET requests and does not allow credentials. The dashboard has no trading controls or API secrets.

## Offline backtest components
- `backtest_replay.py`, `backtest_state_replay.py`, `gap_safe_strategy_replay.py`, and `backtest_orchestrator.py` validate and replay each contiguous candle segment independently; missing candles are never synthesized.
- `backtest_portfolio_replay.py` simulates pending fills, trade exits, midpoint partials, breakeven, 3R targets, and daily/global trade gates in chronological order. When supplied with verified product metadata, it sizes whole contracts, applies taker-default round-trip fees plus GST and adverse exit slippage, and updates daily gates using net outcomes.
- `delta_product_specs.py` validates live Delta India vanilla USD-quoted perpetual metadata, calculates whole-contract risk sizing and round-trip fees including GST only when USD settlement is verified, and compares the approved 0.05% / 0.10% / 0.20% adverse-exit-slippage scenarios. Non-USD settlement is surfaced but blocks USD P&L until an explicit FX conversion model is verified. The metadata fetch is public and read-only.
- `backtest_reporting.py` summarizes externally supplied realized net-R trades, including win rate, profit factor, drawdown, losing streak, per-market results, equity curve, and 0.5% / 1% / 2% risk sensitivity.
- The diagnostic reports gross price-based R separately from costed scenarios. Costed scenarios require a fresh valid product spec for every candidate market and remain subject to the partial-history warning.

## Important limitations
- Historical download is resumable and must be started explicitly; verify its completion and candle coverage before backtesting.
- The stored history currently contains known missing candles; the diagnostic is explicitly partial until every required market/timeframe passes full-range validation.
- Product metadata is fetched from Delta at runtime and its retrieval timestamp/source are returned with diagnostic results; the raw snapshot is not yet persisted as an immutable report artifact. If a product settles in INR or another non-USD asset, USD costed scenarios are intentionally withheld pending a verified FX conversion model.
- The Vercel dashboard code and production build configuration are in the consolidated PR; production deployment and browser-to-Koyeb verification remain outstanding.
- The full 12-month report remains invalid until all required market/timeframe histories are complete and the resulting scenarios are independently reviewed.
- This project must remain read-only until the strategy engine and backtester are independently validated.
