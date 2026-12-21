# CRT-TBS Strategy Rules — Approved Baseline

This document records the user-approved strategy definitions. The engine is research/backtest only; live order execution is not implemented.

## Markets and timeframes
- Trading candidates: XRPUSD, SUIUSD, TRXUSD, ADAUSD, LINKUSD.
- XAUTUSD (gold) is excluded from trading and all backtests; it may be inspected for historical-data integrity only.
- BTCUSD is the optional SMT reference, not a trade candidate in this configuration.
- CRT timeframe: 4H, closed candles only.
- TBS/CISD timeframe: 15M, closed candles only.
- Initial historical test window: 12 months.
- Starting simulated equity: USD 1,000.
- Risk: 1% of current equity per filled trade (compounding).
- Reward target: 3R.
- Stop buffer: 0.05% of entry price beyond Model #1 low/high.
- Pending limit expires after 12 subsequent 15M candles if unfilled.
- Expired/cancelled unfilled orders do not count toward daily filled-trade limits.
- One open trade globally; an active pending order blocks other setups.
- Daily reset: New York midnight. Win or breakeven ends the day; first stop permits one more filled trade; second stop ends the day. An open trade at day end counts.

## CRT and key-level mitigation
- A thick CRT candle has a body strictly larger than both its upper and lower wick.
- Record CRT high, low, and midpoint.
- Key levels: order blocks, normal FVGs, and previous highs/lows. IFVGs are excluded.
- A qualifying key level must be mitigated during the CRT candle or immediately following 4H candle. Mitigation first occurring on the third candle or later is invalid.
- Previous high/low mitigation accepts a wick touch or trade beyond the level.
- FVG mitigation occurs on first entry into the gap; full fill is not required.

## Order blocks and displacement
- Bullish OB: last bearish candle before a strong upward move; its zone is the full wick-to-wick range (low to high).
- Bearish OB: last bullish candle before a strong downward move; its zone is the full wick-to-wick range (low to high).
- Any price entry into that full-range OB zone counts as mitigation; the entire zone does not need to be traversed.
- The displacement candle body must be at least 1.5 times the average body of the preceding 10 candles and close beyond the previous confirmed swing high/low.
- Swing high/low uses a 3-candle pivot; the pivot is confirmed only after its right-hand candle closes.

## FVG
- Bullish FVG: third candle low is above first candle high.
- Bearish FVG: third candle high is below first candle low.
- IFVG is not used.

## SMT
- Optional only; it never blocks a valid setup.
- Bullish: selected asset makes a lower low while BTC does not.
- Bearish: selected asset makes a higher high while BTC does not.

## TBS, Model #1, CISD and entry
- Long TBS: 15M candle trades below CRT low and closes back above CRT low.
- Short TBS: 15M candle trades above CRT high and closes back below CRT high.
- Wick-only sweep without the required close is invalid.
- There must be 2–6 candles between TBS and Model #1; 7 or more is invalid.
- Model #1 is the last opposite-colour candle before the move.
- Long CISD: candle body closes above Model #1 high.
- Short CISD: candle body closes below Model #1 low.
- Entry is a limit at Model #1 open after CISD.

## Exits and daily controls
- Long stop: below Model #1 low by 0.05% of entry.
- Short stop: above Model #1 high by 0.05% of entry.
- Target: 3R.
- If 3R is reached before CRT midpoint, close fully at 3R.
- If CRT midpoint is reached before 3R, close 50% at midpoint, move remaining stop to breakeven, and target remaining 50% at 3R.
- Only filled trades count toward daily trade limits.
- Win/BE ends the day; first stop permits one more trade; second stop ends the day.
- Only one open trade globally. If multiple setups occur simultaneously, first valid setup wins.

## Backtest assumptions
- Include product-specific fees from Delta product metadata.
- Compare slippage scenarios 0.05%, 0.10%, and 0.20%.
- No lookahead: signals only use fully closed candles.
- Limit orders can fill only on candles after order creation.
- If stop and target are both touched in the same candle, assume stop first.
- Report trade list, win rate, average R, total R, profit factor, max drawdown (R and %), longest losing streak, per-market stats, equity curve, and rejected-setup reasons.
- Run sensitivity comparisons at 0.5%, 1%, and 2% risk as well as the approved 1% baseline.

## Implementation notes / unresolved details
- The exact swing lookback/selection policy when multiple confirmed pivots exist needs to be deterministic and documented.
- The exact fill model for maker limit orders and how slippage applies to limit orders must be conservative and must not imply fills merely because a candle's range touches a price.
- Contract-value/quantity conversion and fee calculation must be verified for every product before interpreting USD risk or P&L.
- The current market-data validator is a short-window connectivity/data-quality check, not a 12-month history downloader.
