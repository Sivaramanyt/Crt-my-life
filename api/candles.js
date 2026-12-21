// api/candles.js
// Public Delta Exchange candle data only. No API keys.
// Usage: /api/candles?symbol=XRPUSD&resolution=4h&days=30
//        add &full=1 to return every candle

const DOMAINS = [
    "https://api.india.delta.exchange",
    "https://api.delta.exchange"
];

const RESOLUTION_SECONDS = {
    "15m": 900,
    "4h": 14400
};

const ALLOWED_SYMBOLS = [
    "XRPUSD",
    "SUIUSD",
    "TRXUSD",
    "ADAUSD",
    "LINKUSD",
    "XAUTUSD",
    "BTCUSD"
];

const MAX_CANDLES_PER_REQUEST = 1000;

async function fetchRange(base, symbol, resolution, start, end) {
    const url = new URL(base + "/v2/history/candles");

    url.searchParams.set("symbol", symbol);
    url.searchParams.set("resolution", resolution);
    url.searchParams.set("start", String(start));
    url.searchParams.set("end", String(end));

    const response = await fetch(url.toString(), {
        headers: { "Accept": "application/json" }
    });

    if (!response.ok) {
        throw new Error("HTTP " + response.status);
    }

    const body = await response.json();

    if (!body.success || !Array.isArray(body.result)) {
        throw new Error("Unexpected response format");
    }

    return body.result;
}

async function fetchAllCandles(base, symbol, resolution, days) {
    const step = RESOLUTION_SECONDS[resolution];
    const end = Math.floor(Date.now() / 1000);
    const start = end - days * 86400;
    const chunkSeconds = MAX_CANDLES_PER_REQUEST * step;

    const byTime = new Map();
    let t = start;

    while (t < end) {
        const chunkEnd = Math.min(t + chunkSeconds, end);
        const rows = await fetchRange(base, symbol, resolution, t, chunkEnd);

        for (const row of rows) {
            byTime.set(row.time, {
                time: row.time,
                open: Number(row.open),
                high: Number(row.high),
                low: Number(row.low),
                close: Number(row.close),
                volume: Number(row.volume || 0)
            });
        }

        t = chunkEnd;
    }

    return Array.from(byTime.values()).sort((a, b) => a.time - b.time);
}

module.exports = async (req, res) => {
    const symbol = String(req.query.symbol || "XRPUSD").toUpperCase();
    const resolution = String(req.query.resolution || "4h").toLowerCase();
    const days = Math.min(
        Math.max(parseInt(req.query.days || "30", 10), 1),
        90
    );
    const full = req.query.full === "1";

    if (!ALLOWED_SYMBOLS.includes(symbol)) {
        return res.status(400).json({
            error: "Symbol not allowed",
            allowed: ALLOWED_SYMBOLS
        });
    }

    if (!RESOLUTION_SECONDS[resolution]) {
        return res.status(400).json({
            error: "Resolution must be 15m or 4h"
        });
    }

    const errors = [];

    for (const base of DOMAINS) {
        try {
            const candles = await fetchAllCandles(
                base, symbol, resolution, days
            );

            if (candles.length === 0) {
                errors.push(base + ": no candles returned");
                continue;
            }

            const step = RESOLUTION_SECONDS[resolution];
            const aligned = candles.every(c => c.time % step === 0);
            const first = candles[0];
            const last = candles[candles.length - 1];

            res.setHeader(
                "Cache-Control",
                "s-maxage=60, stale-while-revalidate=300"
            );

            return res.status(200).json({
                source: base,
                symbol: symbol,
                resolution: resolution,
                days: days,
                count: candles.length,
                firstUtc: new Date(first.time * 1000).toISOString(),
                lastUtc: new Date(last.time * 1000).toISOString(),
                alignedToUtcBoundary: aligned,
                candles: full ? candles : candles.slice(-10)
            });

        } catch (error) {
            errors.push(base + ": " + error.message);
        }
    }

    res.status(502).json({
        error: "No candle data available",
        details: errors
    });
};
