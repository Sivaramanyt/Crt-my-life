"""
backend/strategy/crt.py
Step 1 of the CRT-TBS strategy: 4H CRT candle and key-level check.
Pure Python, no third-party packages. Times are UTC unix seconds.

Candle rows: dicts with time (candle OPEN time), open, high, low, close.
"""

from dataclasses import dataclass
from typing import List, Dict, Any

STEP_4H = 4 * 3600

# Owner-approved defaults (answers 1A to 6A)
SWING_SIDE_CANDLES = 2           # swing high/low = 2 candles on each side
STRUCTURE_LOOKBACK = 10          # structure break = close beyond previous 10 candles

# Assumptions to confirm with owner
REQUIRE_FRESH_KEY_LEVEL = True   # key level must not be touched before the CRT candle


@dataclass
class Candle:
    time: int
    open: float
    high: float
    low: float
    close: float

    @property
    def bullish(self) -> bool:
        return self.close > self.open

    @property
    def bearish(self) -> bool:
        return self.close < self.open


@dataclass
class Zone:
    kind: str          # OB_BULL, OB_BEAR, FVG_BULL, FVG_BEAR, SWING_HIGH, SWING_LOW
    low: float
    high: float
    formed_at: int     # index of the candle that completes the zone


def to_candles(rows: List[Dict[str, Any]]) -> List[Candle]:
    return [
        Candle(int(r["time"]), float(r["open"]), float(r["high"]),
               float(r["low"]), float(r["close"]))
        for r in rows
    ]


def closed_only(candles, step, now_ts):
    """Drop candles whose period has not ended yet."""
    return [c for c in candles if c.time + step <= now_ts]


def is_thick(c: Candle) -> bool:
    """Body must be bigger than the upper wick AND the lower wick."""
    body = abs(c.close - c.open)
    upper = c.high - max(c.open, c.close)
    lower = min(c.open, c.close) - c.low
    return body > upper and body > lower


def touches(c: Candle, low: float, high: float) -> bool:
    return c.high >= low and c.low <= high


def is_inverted(zone: Zone, c: Candle) -> bool:
    """An FVG is inverted once a candle closes through its far edge (IFVG)."""
    if zone.kind == "FVG_BULL":
        return c.close < zone.low
    if zone.kind == "FVG_BEAR":
        return c.close > zone.high
    return False


# ---------- Key level detection ----------

def find_fvgs(cs, before):
    zones = []
    for i in range(2, before):
        c1, c3 = cs[i - 2], cs[i]
        if c1.high < c3.low:
            zones.append(Zone("FVG_BULL", c1.high, c3.low, i))
        elif c1.low > c3.high:
            zones.append(Zone("FVG_BEAR", c3.high, c1.low, i))
    return zones


def _last_opposite(cs, k, want_bearish):
    for j in range(k - 1, -1, -1):
        if k - j > STRUCTURE_LOOKBACK:
            break
        if want_bearish and cs[j].bearish:
            return j
        if not want_bearish and cs[j].bullish:
            return j
    return None


def find_order_blocks(cs, before):
    zones = []
    for k in range(STRUCTURE_LOOKBACK, before):
        window = cs[k - STRUCTURE_LOOKBACK:k]
        ck = cs[k]
        if ck.close > max(c.high for c in window):      # bullish structure break
            j = _last_opposite(cs, k, want_bearish=True)
            if j is not None:
                zones.append(Zone("OB_BULL", cs[j].low, cs[j].high, k))
        elif ck.close < min(c.low for c in window):     # bearish structure break
            j = _last_opposite(cs, k, want_bearish=False)
            if j is not None:
                zones.append(Zone("OB_BEAR", cs[j].low, cs[j].high, k))
    return zones


def find_swings(cs, before):
    zones = []
    s = SWING_SIDE_CANDLES
    for i in range(s, before - s):
        c = cs[i]
        neighbours = cs[i - s:i] + cs[i + 1:i + 1 + s]
        if all(c.high > n.high for n in neighbours):
            zones.append(Zone("SWING_HIGH", c.high, c.high, i + s))
        if all(c.low < n.low for n in neighbours):
            zones.append(Zone("SWING_LOW", c.low, c.low, i + s))
    return zones


def find_key_levels(cs, crt_idx):
    zones = (find_fvgs(cs, crt_idx)
             + find_order_blocks(cs, crt_idx)
             + find_swings(cs, crt_idx))
    zones.sort(key=lambda z: z.formed_at, reverse=True)   # nearest first
    return zones


def key_level_ok(zone, cs, crt_idx):
    """Zone must be formed before the CRT candle, untouched (if fresh rule on), not inverted."""
    for j in range(zone.formed_at + 1, crt_idx):
        c = cs[j]
        if REQUIRE_FRESH_KEY_LEVEL and touches(c, zone.low, zone.high):
            return False
        if is_inverted(zone, c):
            return False
    return True


# ---------- CRT check ----------

def check_crt(cs, idx):
    c = cs[idx]
    result = {
        "crt_time": c.time,
        "direction": "bullish" if c.bullish else "bearish",
        "crt_high": c.high,
        "crt_low": c.low,
        "crt_50": (c.high + c.low) / 2,
        "key_level": None,
        "key_low": None,
        "key_high": None,
        "mitigated_by": None,
        "status": "rejected",
        "reason": "",
    }

    if idx + 1 >= len(cs):
        result["status"] = "pending"
        result["reason"] = "waiting for 2nd candle to close"
        return result

    zones = find_key_levels(cs, idx)
    if not zones:
        result["reason"] = "no key level before CRT candle"
        return result

    for zone in zones:
        for touch_idx, label in ((idx, "CRT candle"), (idx + 1, "2nd candle")):
            if touches(cs[touch_idx], zone.low, zone.high) and key_level_ok(zone, cs, idx):
                result.update(
                    status="valid",
                    key_level=zone.kind,
                    key_low=zone.low,
                    key_high=zone.high,
                    mitigated_by=label,
                    reason="",
                )
                return result

    result["reason"] = "no valid key level mitigated by CRT or 2nd candle"
    return result


def scan_crt(rows, now_ts):
    """Return a result for every thick closed 4H candle (valid, rejected or pending)."""
    cs = closed_only(to_candles(rows), STEP_4H, now_ts)
    results = []
    for idx, c in enumerate(cs):
        if is_thick(c):
            results.append(check_crt(cs, idx))
    return results
