// api/market.js
// Public Delta Exchange market data only. No API keys.

const DOMAINS = [
    "https://api.india.delta.exchange",
    "https://api.delta.exchange"
];

const WANTED = [
    "XRPUSD",
    "SUIUSD",
    "TRXUSD",
    "ADAUSD",
    "LINKUSD",
    "XAUTUSD",
    "BTCUSD"
];

async function fetchTickers(base) {
    const response = await fetch(base + "/v2/tickers", {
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

module.exports = async (req, res) => {
    const errors = [];

    for (const base of DOMAINS) {
        try {
            const tickers = await fetchTickers(base);
            const bySymbol = new Map(
                tickers.map(t => [t.symbol, t])
            );

            const markets = [];
            const missing = [];

            for (const symbol of WANTED) {
                const t = bySymbol.get(symbol);

                if (!t) {
                    missing.push(symbol);
                    continue;
                }

                const price = Number(t.close || t.mark_price);
                const open = Number(t.open);
                const changePct = open > 0
                    ? ((price - open) / open) * 100
                    : null;

                markets.push({
                    symbol: symbol,
                    price: price,
                    changePct: changePct,
                    volumeUsd: Number(t.turnover_usd || 0)
                });
            }

            if (markets.length > 0) {
                res.setHeader(
                    "Cache-Control",
                    "s-maxage=10, stale-while-revalidate=30"
                );

                return res.status(200).json({
                    source: base,
                    updatedAt: new Date().toISOString(),
                    markets: markets,
                    missing: missing
                });
            }

            errors.push(base + ": none of the symbols were found");

        } catch (error) {
            errors.push(base + ": " + error.message);
        }
    }

    res.status(502).json({
        error: "No market data available",
        details: errors
    });
};
