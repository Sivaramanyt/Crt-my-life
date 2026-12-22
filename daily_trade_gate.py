"""Daily and global trade-entry gates for offline CRT-TBS backtests.

All timestamps are Unix seconds. Daily boundaries use America/New_York.
Only filled trades count toward daily outcomes; pending orders reserve the
single global slot but do not consume a daily trade.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

NEW_YORK = ZoneInfo("America/New_York")


def trading_day_key(timestamp: int) -> str:
    """Return the New York calendar date for a Unix timestamp."""
    if not isinstance(timestamp, int) or isinstance(timestamp, bool) or timestamp < 0:
        raise ValueError("timestamp must be a non-negative integer")
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).astimezone(NEW_YORK).date().isoformat()


@dataclass
class _DayState:
    filled_trades: int = 0
    stop_losses: int = 0
    locked: bool = False


@dataclass
class DailyGlobalTradeGate:
    """Track one global pending/open slot and approved daily trade limits."""

    days: dict[str, _DayState] = field(default_factory=dict)
    pending: bool = False
    open_trade: bool = False
    open_trade_day: str | None = None

    def _state(self, day: str) -> _DayState:
        return self.days.setdefault(day, _DayState())

    def can_start_setup(self, timestamp: int) -> bool:
        """Whether a new setup may reserve the global slot at this time."""
        day = trading_day_key(timestamp)
        if self.open_trade_day is not None and self.open_trade_day != day:
            # A trade still open at New York midnight counts against its entry day.
            self._state(self.open_trade_day).locked = True
        state = self._state(day)
        return not self.pending and not self.open_trade and not state.locked

    def reserve_pending(self, timestamp: int) -> bool:
        """Reserve the global slot for a pending order if the daily gate allows it."""
        if not self.can_start_setup(timestamp):
            return False
        self.pending = True
        return True

    def cancel_pending(self) -> None:
        """Release an expired or cancelled unfilled order; it consumes no daily trade."""
        if not self.pending:
            raise ValueError("no pending order to cancel")
        self.pending = False

    def mark_filled(self, timestamp: int) -> None:
        """Convert the reserved pending slot into one filled open trade."""
        if not self.pending or self.open_trade:
            raise ValueError("a pending order is required and no trade may already be open")
        day = trading_day_key(timestamp)
        if self._state(day).locked:
            raise ValueError("daily trade gate is locked")
        self.pending = False
        self.open_trade = True
        self.open_trade_day = day
        self._state(day).filled_trades += 1

    def close_trade(self, outcome: str) -> None:
        """Close the active trade with outcome 'win', 'breakeven', or 'stop'."""
        if not self.open_trade or self.open_trade_day is None:
            raise ValueError("no open trade to close")
        if outcome not in ("win", "breakeven", "stop"):
            raise ValueError("outcome must be win, breakeven, or stop")
        state = self._state(self.open_trade_day)
        self.open_trade = False
        self.open_trade_day = None
        if outcome in ("win", "breakeven"):
            state.locked = True
        else:
            state.stop_losses += 1
            if state.stop_losses >= 2:
                state.locked = True

    def daily_status(self, timestamp: int) -> dict[str, int | bool]:
        """Return a read-only snapshot of the New York day's gate state."""
        state = self._state(trading_day_key(timestamp))
        return {
            "filled_trades": state.filled_trades,
            "stop_losses": state.stop_losses,
            "locked": state.locked,
            "pending": self.pending,
            "open_trade": self.open_trade,
        }
