"""Deterministic performance reporting for offline CRT-TBS trade replays.

Inputs are realized trade outcomes in R units after the caller has applied
verified fees and execution costs. This module intentionally does not infer
contract multipliers, fees, or USD P&L from candle prices.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Iterable

from strategy_engine import SYMBOLS


@dataclass(frozen=True)
class RealizedTrade:
    symbol: str
    exit_time: int
    net_r: float

    def validate(self) -> None:
        if self.symbol not in SYMBOLS:
            raise ValueError("trade symbol must be an approved non-gold market")
        if isinstance(self.exit_time, bool) or not isinstance(self.exit_time, int) or self.exit_time < 0:
            raise ValueError("exit_time must be a non-negative integer")
        if not isfinite(float(self.net_r)):
            raise ValueError("net_r must be finite")


def _longest_losing_streak(values: Iterable[float]) -> int:
    longest = current = 0
    for value in values:
        if value < 0:
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    return longest


def summarize_realized_trades(
    trades: Iterable[RealizedTrade],
    starting_equity: float = 1000.0,
    risk_fraction: float = 0.01,
) -> dict:
    """Summarize chronological net-R outcomes and compounding equity.

    net_r must already include any verified fees/slippage. No trade quantity,
    contract value, or USD profit is guessed here.
    """
    if not isfinite(float(starting_equity)) or starting_equity <= 0:
        raise ValueError("starting_equity must be finite and positive")
    if not isfinite(float(risk_fraction)) or not 0 < risk_fraction <= 1:
        raise ValueError("risk_fraction must be between zero and one")

    ordered = list(trades)
    for trade in ordered:
        trade.validate()
    if any(a.exit_time > b.exit_time for a, b in zip(ordered, ordered[1:])):
        raise ValueError("trades must be supplied in chronological exit order")

    equity = float(starting_equity)
    peak = equity
    max_drawdown_usd = 0.0
    max_drawdown_pct = 0.0
    curve = [{"trade": 0, "exit_time": None, "equity": equity, "drawdown_pct": 0.0}]
    wins = losses = breakevens = 0
    total_r = 0.0
    by_symbol: dict[str, list[float]] = {}

    for index, trade in enumerate(ordered, start=1):
        r = float(trade.net_r)
        total_r += r
        wins += r > 0
        losses += r < 0
        breakevens += r == 0
        by_symbol.setdefault(trade.symbol, []).append(r)
        equity *= 1.0 + risk_fraction * r
        if equity <= 0:
            equity = 0.0
        peak = max(peak, equity)
        drawdown = peak - equity
        drawdown_pct = (drawdown / peak * 100.0) if peak else 0.0
        max_drawdown_usd = max(max_drawdown_usd, drawdown)
        max_drawdown_pct = max(max_drawdown_pct, drawdown_pct)
        curve.append({
            "trade": index,
            "exit_time": trade.exit_time,
            "equity": round(equity, 8),
            "drawdown_pct": round(drawdown_pct, 8),
        })

    gross_profit_r = sum(t.net_r for t in ordered if t.net_r > 0)
    gross_loss_r = -sum(t.net_r for t in ordered if t.net_r < 0)
    profit_factor = (
        gross_profit_r / gross_loss_r if gross_loss_r > 0
        else (None if gross_profit_r == 0 else float("inf"))
    )
    per_symbol = {}
    for symbol, values in sorted(by_symbol.items()):
        positives = sum(v > 0 for v in values)
        per_symbol[symbol] = {
            "trades": len(values),
            "wins": positives,
            "win_rate_pct": positives / len(values) * 100.0,
            "total_r": sum(values),
            "average_r": sum(values) / len(values),
        }

    count = len(ordered)
    return {
        "trade_count": count,
        "wins": wins,
        "losses": losses,
        "breakevens": breakevens,
        "win_rate_pct": wins / count * 100.0 if count else 0.0,
        "total_r": total_r,
        "average_r": total_r / count if count else 0.0,
        "gross_profit_r": gross_profit_r,
        "gross_loss_r": gross_loss_r,
        "profit_factor": profit_factor,
        "longest_losing_streak": _longest_losing_streak(t.net_r for t in ordered),
        "starting_equity": starting_equity,
        "ending_equity": round(equity, 8),
        "max_drawdown_usd": round(max_drawdown_usd, 8),
        "max_drawdown_pct": round(max_drawdown_pct, 8),
        "risk_fraction": risk_fraction,
        "equity_curve": curve,
        "per_symbol": per_symbol,
        "cost_model": "caller_supplied_net_R; contract fees and slippage not inferred",
    }


def risk_sensitivity(
    trades: Iterable[RealizedTrade],
    starting_equity: float = 1000.0,
) -> dict[str, dict]:
    """Recalculate identical net-R outcomes at the approved 0.5%, 1%, 2% risks."""
    ordered = tuple(trades)
    return {
        "0.5%": summarize_realized_trades(ordered, starting_equity, 0.005),
        "1.0%": summarize_realized_trades(ordered, starting_equity, 0.01),
        "2.0%": summarize_realized_trades(ordered, starting_equity, 0.02),
    }



def summarize_costed_portfolio_trades(
    trades: Iterable[object],
    starting_equity_usd: float = 1000.0,
) -> dict:
    """Summarize actual costed trade USD P&L and equity path.

    Each trade must expose symbol, closed_at, net_r, net_pnl_usd, and fees_usd.
    This differs from the generic R-only report: equity is advanced by actual
    contract-sized net USD P&L, preserving integer-contract and fee effects.
    """
    if not isfinite(float(starting_equity_usd)) or starting_equity_usd <= 0:
        raise ValueError("starting_equity_usd must be finite and positive")
    ordered = list(trades)
    for trade in ordered:
        if getattr(trade, "symbol", None) not in SYMBOLS:
            raise ValueError("costed trade symbol must be an approved market")
        exit_time = getattr(trade, "closed_at", None)
        if isinstance(exit_time, bool) or not isinstance(exit_time, int) or exit_time < 0:
            raise ValueError("costed trade closed_at must be a non-negative integer")
        for field in ("net_r", "net_pnl_usd", "fees_usd"):
            value = getattr(trade, field, None)
            if value is None or not isfinite(float(value)):
                raise ValueError(f"costed trade {field} must be finite and present")
    if any(a.closed_at > b.closed_at for a, b in zip(ordered, ordered[1:])):
        raise ValueError("costed trades must be in chronological exit order")

    equity = float(starting_equity_usd)
    peak = equity
    max_drawdown_usd = 0.0
    max_drawdown_pct = 0.0
    equity_curve = [{
        "trade": 0, "exit_time": None,
        "equity": equity, "drawdown_pct": 0.0,
    }]
    by_symbol: dict[str, list[object]] = {}
    wins = losses = breakevens = 0
    total_net_r = total_fees = gross_profit = gross_loss = 0.0
    longest = current_losing = 0

    for index, trade in enumerate(ordered, start=1):
        pnl = float(trade.net_pnl_usd)
        net_r = float(trade.net_r)
        fee = float(trade.fees_usd)
        wins += pnl > 0
        losses += pnl < 0
        breakevens += pnl == 0
        total_net_r += net_r
        total_fees += fee
        gross_profit += max(0.0, pnl)
        gross_loss += max(0.0, -pnl)
        if pnl < 0:
            current_losing += 1
            longest = max(longest, current_losing)
        else:
            current_losing = 0
        by_symbol.setdefault(trade.symbol, []).append(trade)
        equity += pnl
        peak = max(peak, equity)
        drawdown = peak - equity
        drawdown_pct = drawdown / peak * 100.0 if peak > 0 else 0.0
        max_drawdown_usd = max(max_drawdown_usd, drawdown)
        max_drawdown_pct = max(max_drawdown_pct, drawdown_pct)
        equity_curve.append({
            "trade": index, "exit_time": trade.closed_at,
            "equity": round(equity, 8),
            "drawdown_pct": round(drawdown_pct, 8),
        })

    count = len(ordered)
    per_symbol = {}
    for symbol, symbol_trades in sorted(by_symbol.items()):
        symbol_pnl = [float(t.net_pnl_usd) for t in symbol_trades]
        symbol_r = [float(t.net_r) for t in symbol_trades]
        per_symbol[symbol] = {
            "trades": len(symbol_trades),
            "wins": sum(value > 0 for value in symbol_pnl),
            "win_rate_pct": sum(value > 0 for value in symbol_pnl) / len(symbol_pnl) * 100.0,
            "net_pnl_usd": sum(symbol_pnl),
            "total_net_r": sum(symbol_r),
            "average_net_r": sum(symbol_r) / len(symbol_r),
            "fees_usd": sum(float(t.fees_usd) for t in symbol_trades),
        }

    profit_factor = gross_profit / gross_loss if gross_loss > 0 else None
    return {
        "trade_count": count,
        "wins": wins,
        "losses": losses,
        "breakevens": breakevens,
        "win_rate_pct": wins / count * 100.0 if count else 0.0,
        "total_net_r": total_net_r,
        "average_net_r": total_net_r / count if count else 0.0,
        "gross_profit_usd": gross_profit,
        "gross_loss_usd": gross_loss,
        "profit_factor": profit_factor,
        "profit_factor_unbounded": gross_loss == 0 and gross_profit > 0,
        "total_net_pnl_usd": sum(float(t.net_pnl_usd) for t in ordered),
        "total_fees_usd": total_fees,
        "longest_losing_streak": longest,
        "starting_equity_usd": starting_equity_usd,
        "ending_equity_usd": round(equity, 8),
        "max_drawdown_usd": round(max_drawdown_usd, 8),
        "max_drawdown_pct": round(max_drawdown_pct, 8),
        "equity_curve": equity_curve,
        "per_symbol": per_symbol,
        "cost_model": "verified-contract-size; taker-default fees + GST; adverse exit-only slippage",
    }
