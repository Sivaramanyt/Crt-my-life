"""Pure, read-only CRT-TBS strategy calculations.

No exchange order functions, API credentials, or live-trading code belong here.
All inputs must be fully closed candles; callers are responsible for filtering them.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Sequence

Side = Literal["long", "short"]

RISK_FRACTION = 0.01
STARTING_EQUITY_USD = 1_000.0
STOP_BUFFER_FRACTION = 0.0005
REWARD_MULTIPLE = 3.0
PENDING_EXPIRY_CANDLES = 12
MODEL1_MIN_GAP = 2
MODEL1_MAX_GAP = 6
DISPLACEMENT_MULTIPLE = 1.5
DISPLACEMENT_LOOKBACK = 10
SLIPPAGE_SCENARIOS = (0.0005, 0.0010, 0.0020)
SYMBOLS = ("XRPUSD", "SUIUSD", "TRXUSD", "ADAUSD", "LINKUSD", "XAUTUSD")
SMT_REFERENCE = "BTCUSD"


@dataclass(frozen=True)
class Candle:
    time: int
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0

    @property
    def body_size(self) -> float:
        return abs(self.close - self.open)

    @property
    def upper_wick(self) -> float:
        return self.high - max(self.open, self.close)

    @property
    def lower_wick(self) -> float:
        return min(self.open, self.close) - self.low

    @property
    def is_bullish(self) -> bool:
        return self.close > self.open

    @property
    def is_bearish(self) -> bool:
        return self.close < self.open


@dataclass(frozen=True)
class PriceZone:
    low: float
    high: float
    kind: str

    def __post_init__(self) -> None:
        if self.low > self.high:
            raise ValueError("Zone low must be less than or equal to zone high")


@dataclass(frozen=True)
class Pivot:
    index: int
    price: float
    kind: Literal["high", "low"]
    confirmed_at_index: int


def is_thick_crt_candle(candle: Candle) -> bool:
    """CRT candle body must be strictly larger than both wicks."""
    return candle.body_size > candle.upper_wick and candle.body_size > candle.lower_wick


def crt_midpoint(high: float, low: float) -> float:
    if high < low:
        raise ValueError("CRT high cannot be below CRT low")
    return (high + low) / 2.0


def detect_fvg(first: Candle, middle: Candle, third: Candle) -> PriceZone | None:
    """Detect a normal three-candle FVG; inverse FVG logic is intentionally absent."""
    if third.low > first.high:
        return PriceZone(low=first.high, high=third.low, kind="bullish_fvg")
    if third.high < first.low:
        return PriceZone(low=third.high, high=first.low, kind="bearish_fvg")
    return None


def fvg_mitigated_on_first_entry(zone: PriceZone, candle: Candle) -> bool:
    """Any overlap with the FVG counts; a complete fill is not required."""
    return candle.high >= zone.low and candle.low <= zone.high


def zone_touched(zone: PriceZone, candle: Candle) -> bool:
    """Price traded into any part of a price zone."""
    return candle.high >= zone.low and candle.low <= zone.high


def previous_high_mitigated(level: float, candle: Candle) -> bool:
    return candle.high >= level


def previous_low_mitigated(level: float, candle: Candle) -> bool:
    return candle.low <= level


def mitigation_is_in_window(relative_4h_candle_index: int) -> bool:
    """Only the CRT candle (index 0) or its immediate successor (index 1) qualify."""
    return relative_4h_candle_index in (0, 1)


def confirmed_pivot(candles: Sequence[Candle], middle_index: int) -> Pivot | None:
    """Three-candle pivot; right-hand candle must exist and therefore be closed."""
    if middle_index < 1 or middle_index + 1 >= len(candles):
        return None
    left, middle, right = candles[middle_index - 1:middle_index + 2]
    if middle.high > left.high and middle.high > right.high:
        return Pivot(middle_index, middle.high, "high", middle_index + 1)
    if middle.low < left.low and middle.low < right.low:
        return Pivot(middle_index, middle.low, "low", middle_index + 1)
    return None


def is_displacement(
    candle: Candle,
    side: Side,
    previous_body_sizes: Sequence[float],
    confirmed_swing_level: float | None,
) -> bool:
    """Requires 10 preceding bodies, 1.5x their average, and a structure break."""
    if len(previous_body_sizes) < DISPLACEMENT_LOOKBACK or confirmed_swing_level is None:
        return False
    lookback = previous_body_sizes[-DISPLACEMENT_LOOKBACK:]
    if any(value < 0 for value in lookback):
        return False
    average_body = sum(lookback) / DISPLACEMENT_LOOKBACK
    if average_body <= 0 or candle.body_size < DISPLACEMENT_MULTIPLE * average_body:
        return False
    if side == "long":
        return candle.is_bullish and candle.close > confirmed_swing_level
    return candle.is_bearish and candle.close < confirmed_swing_level


def order_block_zone(ob_candle: Candle, side: Side) -> PriceZone:
    """Return the full wick-to-wick OB range.

    Bullish OBs must be bearish candles; bearish OBs must be bullish candles.
    """
    if side == "long" and not ob_candle.is_bearish:
        raise ValueError("A bullish order block must use a bearish candle")
    if side == "short" and not ob_candle.is_bullish:
        raise ValueError("A bearish order block must use a bullish candle")
    return PriceZone(low=ob_candle.low, high=ob_candle.high, kind=f"{side}_order_block")


def find_model1_order_block(prior_candles: Sequence[Candle], side: Side) -> Candle | None:
    """Last opposite-colour candle before the displacement leg."""
    for candle in reversed(prior_candles):
        if side == "long" and candle.is_bearish:
            return candle
        if side == "short" and candle.is_bullish:
            return candle
    return None


def is_valid_model1_spacing(candles_between_tbs_and_model1: int) -> bool:
    return MODEL1_MIN_GAP <= candles_between_tbs_and_model1 <= MODEL1_MAX_GAP


def detect_tbs(candle: Candle, side: Side, crt_high: float, crt_low: float) -> bool:
    """Wick must sweep the CRT boundary and the candle body must close back inside."""
    if side == "long":
        return candle.low < crt_low and candle.close > crt_low
    return candle.high > crt_high and candle.close < crt_high


def cisd_confirmed(candle: Candle, side: Side, model1_high: float, model1_low: float) -> bool:
    """CISD requires a candle body close beyond the Model #1 extreme."""
    if side == "long":
        return candle.close > model1_high
    return candle.close < model1_low


def limit_entry_price(model1: Candle) -> float:
    return model1.open


def stop_loss_price(
    side: Side,
    entry_price: float,
    model1_high: float,
    model1_low: float,
    buffer_fraction: float = STOP_BUFFER_FRACTION,
) -> float:
    if entry_price <= 0 or buffer_fraction < 0:
        raise ValueError("Entry price must be positive and buffer cannot be negative")
    buffer = entry_price * buffer_fraction
    return model1_low - buffer if side == "long" else model1_high + buffer


def target_price(entry_price: float, stop_price: float, side: Side) -> float:
    risk_distance = abs(entry_price - stop_price)
    if risk_distance <= 0:
        raise ValueError("Entry and stop prices must differ")
    return entry_price + REWARD_MULTIPLE * risk_distance if side == "long" else entry_price - REWARD_MULTIPLE * risk_distance


def risk_budget(equity: float, risk_fraction: float = RISK_FRACTION) -> float:
    if equity <= 0 or not 0 < risk_fraction <= 1:
        raise ValueError("Equity and risk fraction must be positive")
    return equity * risk_fraction


def position_quantity(equity: float, entry_price: float, stop_price: float) -> float:
    """Base-asset quantity for linear P&L: risk budget / price distance."""
    distance = abs(entry_price - stop_price)
    if distance <= 0:
        raise ValueError("Entry and stop prices must differ")
    return risk_budget(equity) / distance


def pending_order_expired(subsequent_closed_candles: int) -> bool:
    """Expires after 12 subsequent 15-minute candles without a fill."""
    return subsequent_closed_candles >= PENDING_EXPIRY_CANDLES


def bullish_smt(asset_makes_lower_low: bool, btc_makes_lower_low: bool) -> bool:
    return asset_makes_lower_low and not btc_makes_lower_low


def bearish_smt(asset_makes_higher_high: bool, btc_makes_higher_high: bool) -> bool:
    return asset_makes_higher_high and not btc_makes_higher_high
