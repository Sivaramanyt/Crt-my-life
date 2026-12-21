"""
crt.py - 4H CRT candle and key-level detection.

Rules:
- CRT candle: closed 4H candle whose body is bigger than BOTH its upper and lower wick.
- Direction: bullish if the CRT candle is bullish, bearish if it is bearish.
- Key level must match CRT direction:
    bullish CRT -> FVG_BULL, OB_BULL
    bearish CRT -> FVG_BEAR, OB_BEAR
  Swing highs/lows are detected but never match a direction, so they are not used.
- Key level must form before the CRT candle and stay fresh
  (no touch or inversion between formation and the CRT candle).
- Key level must be mitigated (any wick touch) by the CRT candle or the 2nd candle after it.
  A 3rd or later candle does not count.
- IFVG (zone closed through against its direction) is invalid.
- Only closed candles are used.
"""

from dataclasses import dataclass

STEP_4H = 4 * 3600
SWING_SIDE_CANDLES = 2
STRUCTURE_LOOKBACK = 10
REQUIRE_FRESH_KEY_LEVEL = True

BULLISH_KEY = {"FVG_BULL", "OB_BULL"}
BEARISH_KEY = {"FVG_BEAR", "OB_BEAR"}


@dataclass
class Candle:
    time: int       # open time, unix seconds (UTC)
    open: float
    high: float
    low: float
    close: float

    @property
    def bullish(self):
        return self.close > self.open

    @property
    def bearish(self):
        return self.close < self.open


@dataclass
class Zone:
    kind: str        # FVG_BULL, FVG_BEAR, OB_BULL, OB_BEAR, SWING_HIGH, SWING_LOW
    low: float
    high: float
    formed_at: int   # index of the candle that made the zone known


def to_candles(rows):
    out = []
    for r in rows:
        out.append(Candle(
            time=int(r["time"]),
            open=float(r["open"]),
            high=float(r["high"]),
            low=float(r["low"]),
            close=float(r["close"]),
        ))
    out.sort(key=lambda c: c.time)
    return out


def closed_only(candles, step, now_ts):
    return [c for c in candles if c.time + step <= now_ts]


def is_thick(c):
    body = abs(c.close - c.open)
    upper = c.high - max(c.open, c.close)
    lower = min(c.open, c.close) - c.low
    return body > upper and body > lower


def touches(c, low, high):
    return c.low <= high and c.high >= low


def is_inverted(zone, c):
    """A candle closing fully through the zone against its direction."""
    if zone.kind.endswith("BULL"):
        return c.close < zone.low
    if zone.kind.endswith("BEAR"):
        return c.close > zone.high
    return False


def zone_matches_direction(zone, direction):
    """direction is the CRT direction: 'bullish' or 'bearish'."""
    if direction == "bullish":
        return zone.kind in BULLISH_KEY
    if direction == "bearish":
        return zone.kind in BEARISH_KEY
    return False


def find_fvgs(cs, before):
    zones = []
    for i in range(len(cs) - 2):
        m = i + 2
        if m >= before:
            break
        a, c = cs[i], cs[m]
        if a.high < c.low:
            zones.append(Zone("FVG_BULL", a.high, c.low, m))
        elif a.low > c.high:
            zones.append(Zone("FVG_BEAR", c.high, a.low, m))
    return zones


def find_order_blocks(cs, before):
    zones = []
    for k in range(STRUCTURE_LOOKBACK, min(before, len(cs))):
        c = cs[k]
        prior = cs[k - STRUCTURE_LOOKBACK:k]
        if c.bullish and c.close > max(p.high for p in prior):
            kind = "OB_BULL"
            want_bearish = True    # OB = last bearish candle before the break
        elif c.bearish and c.close < min(p.low for p in prior):
            kind = "OB_BEAR"
            want_bearish = False   # OB = last bullish candle before the break
        else:
            continue
        for j in range(k - 1, -1, -1):
            ob = cs[j]
            if (want_bearish and ob.bearish) or (not want_bearish and ob.bullish):
                zones.append(Zone(kind, ob.low, ob.high, k))
                break
    return zones


def find_swings(cs, before):
    zones = []
    s = SWING_SIDE_CANDLES
    for i in range(s, min(before, len(cs)) - s):
        c = cs[i]
        neighbours = cs[i - s:i] + cs[i + 1:i + 1 + s]
        if all(c.high > p.high for p in neighbours):
            zones.append(Zone("SWING_HIGH", c.high, c.high, i + s))
        if all(c.low < p.low for p in neighbours):
            zones.append(Zone("SWING_LOW", c.low, c.low, i + s))
    return zones


def find_key_levels(cs, crt_idx):
    return (find_fvgs(cs, crt_idx)
            + find_order_blocks(cs, crt_idx)
            + find_swings(cs, crt_idx))


def _result(crt, status, reason="", zone=None, mitigated_by=None):
    return {
        "crt_time": crt.time,
        "direction": "bullish" if crt.bullish else "bearish",
        "crt_high": crt.high,
        "crt_low": crt.low,
        "crt_50": (crt.high + crt.low) / 2,
        "key_level": zone.kind if zone else None,
        "key_low": zone.low if zone else None,
        "key_high": zone.high if zone else None,
        "mitigated_by": mitigated_by,
        "status": status,
        "reason": reason,
    }


def check_crt(cs, idx):
    crt = cs[idx]
    direction = "bullish" if crt.bullish else "bearish"
    has_2nd = idx + 1 < len(cs)

    zones = [z for z in find_key_levels(cs, idx)
             if zone_matches_direction(z, direction)]
    if not zones:
        return _result(crt, "rejected", "no key level before CRT candle")

    zones.sort(key=lambda z: z.formed_at, reverse=True)  # most recent first

    for zone in zones:
        # Freshness: no touch or inversion between formation and CRT candle.
        if REQUIRE_FRESH_KEY_LEVEL:
            stale = any(
                touches(cs[j], zone.low, zone.high) or is_inverted(zone, cs[j])
                for j in range(zone.formed_at + 1, idx)
            )
            if stale:
                continue

        # Mitigation: CRT candle, or the 2nd candle after it.
        if is_inverted(zone, crt):
            continue  # IFVG, invalid
        if touches(crt, zone.low, zone.high):
            return _result(crt, "valid", "", zone, "CRT candle")
        if has_2nd:
            c2 = cs[idx + 1]
            if is_inverted(zone, c2):
                continue
            if touches(c2, zone.low, zone.high):
                return _result(crt, "valid", "", zone, "2nd candle")

    if not has_2nd:
        return _result(crt, "pending", "waiting for 2nd candle to close")
    return _result(crt, "rejected",
                   "no valid key level mitigated by CRT or 2nd candle")


def scan_crt(rows, now_ts):
    cs = closed_only(to_candles(rows), STEP_4H, now_ts)
    return [check_crt(cs, i) for i in range(len(cs)) if is_thick(cs[i])]
