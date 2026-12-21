"use strict";

// =====================================
// CRT AUTOTRADER
// Dashboard version 1.0
// No live trading or account credentials
// =====================================

const tradingPairs = [
    {
        symbol: "XRPUSD",
        name: "Ripple",
        icon: "XRP"
    },
    {
        symbol: "SUIUSD",
        name: "Sui",
        icon: "SUI"
    },
    {
        symbol: "TRXUSD",
        name: "TRON",
        icon: "TRX"
    },
    {
        symbol: "ADAUSD",
        name: "Cardano",
        icon: "ADA"
    },
    {
        symbol: "LINKUSD",
        name: "Chainlink",
        icon: "LINK"
    },
    {
        symbol: "XAUTUSD",
        name: "Tether Gold",
        icon: "XAUT"
    }
];

const strategyRules = [
    ["Higher timeframe", "4 Hours"],
    ["Lower timeframe", "15 Minutes"],
    ["Strategy", "CRT + TBS"],
    ["CRT candle", "Thick body"],
    ["CRT midpoint", "50%"],
    ["Key levels", "OB / FVG / High / Low"],
    ["IFVG", "Invalid"],
    ["Key-level timing", "1st or 2nd candle"],
    ["SMT timeframe", "4H"],
    ["SMT reference", "BTCUSD"],
    ["SMT required", "No"],
    ["Missing SMT", "Alert only"],
    ["TBS", "Body break"],
    ["TWS", "Invalid"],
    ["TBS candles", "2 to 6"],
    ["Model #1", "Opposite colour"],
    ["CISD", "Body confirmation"],
    ["Entry type", "Limit order"],
    ["Entry price", "Model #1 open"],
    ["Order expiry", "3 hours"],
    ["Stop loss", "Beyond Model #1"],
    ["SL buffer", "To be confirmed"],
    ["Risk reward", "1 : 3"],
    ["Partial booking", "50% if midpoint first"],
    ["Breakeven", "After partial"],
    ["Max open trades", "1"],
    ["Max daily trades", "2"],
    ["After winning", "Stop for day"],
    ["Pending order", "Block new entries"],
    ["Timezone", "New York"],
    ["Trading mode", "Disabled"]
];

const strategyChecks = [
    "4H CRT candle",
    "Key-level mitigation",
    "CRT high / low sweep",
    "SMT divergence (optional)",
    "15M TBS formation",
    "2–6 candle validation",
    "Model #1 identification",
    "CISD body confirmation",
    "Risk validation",
    "Limit order placement"
];

// =====================================
// PAGE NAVIGATION
// =====================================

const navButtons = document.querySelectorAll(
    ".nav-item"
);

const pages = document.querySelectorAll(
    ".page"
);

function showPage(pageId) {

    const page = document.getElementById(pageId);

    if (!page || !page.classList.contains("page")) {
        return;
    }

    pages.forEach(item => {
        item.classList.remove("active");
    });

    navButtons.forEach(button => {
        button.classList.toggle(
            "active",
            button.dataset.page === pageId
        );
    });

    page.classList.add("active");

    window.scrollTo({
        top: 0,
        behavior: "instant"
    });

    localStorage.setItem(
        "crt-current-page",
        pageId
    );
}

navButtons.forEach(button => {

    button.addEventListener("click", () => {

        showPage(button.dataset.page);

    });

});

// =====================================
// DATE AND TIME
// =====================================

function updateClock() {

    const now = new Date();

    const date = new Intl.DateTimeFormat(
        "en-US",
        {
            timeZone: "America/New_York",
            weekday: "short",
            day: "numeric",
            month: "short",
            year: "numeric"
        }
    ).format(now);

    const nyTime = new Intl.DateTimeFormat(
        "en-US",
        {
            timeZone: "America/New_York",
            hour: "2-digit",
            minute: "2-digit",
            second: "2-digit",
            hour12: true
        }
    ).format(now);

    document.getElementById(
        "currentDate"
    ).textContent = date;

    document.getElementById(
        "nyTime"
    ).textContent = nyTime;

}

// =====================================
// MARKET SCANNER
// =====================================

function renderMarkets() {

    const container = document.getElementById(
        "marketList"
    );

    container.replaceChildren();

    tradingPairs.forEach(pair => {

        const card = document.createElement("div");

        card.className = "market-card";

        card.innerHTML = `
            <div class="coin">

                <div class="coin-icon">
                    ${pair.icon}
                </div>

                <div>
                    <h4>${pair.symbol}</h4>
                    <p>${pair.name}</p>
                </div>

            </div>

            <div class="market-price">

                <strong id="price-${pair.symbol}">
                    —
                </strong>

                <small id="change-${pair.symbol}">
                    Disconnected
                </small>

            </div>
        `;

        container.appendChild(card);

    });

}

// =====================================
// STRATEGY SETTINGS
// =====================================

function createRow(label, value, valueClass = "") {

    const row = document.createElement("div");

    row.className = "row";

    const title = document.createElement("span");

    title.textContent = label;

    const result = document.createElement("strong");

    result.textContent = value;

    if (valueClass) {
        result.className = valueClass;
    }

    row.append(title, result);

    return row;

}

function renderSettings() {

    const container = document.getElementById(
        "strategySettings"
    );

    container.replaceChildren();

    strategyRules.forEach(([label, value]) => {

        container.appendChild(
            createRow(label, value)
        );

    });

}

// =====================================
// STRATEGY CHECKLIST
// =====================================

function renderChecks() {

    const container = document.getElementById(
        "checks"
    );

    container.replaceChildren();

    strategyChecks.forEach(check => {

        container.appendChild(
            createRow(
                check,
                "Waiting",
                "yellow"
            )
        );

    });

}

// =====================================
// INITIALIZE DASHBOARD
// =====================================

function initializeDashboard() {

    renderMarkets();

    renderSettings();

    renderChecks();

    updateClock();

    setInterval(updateClock, 1000);

    const previousPage = localStorage.getItem(
        "crt-current-page"
    );

    if (previousPage) {
        showPage(previousPage);
    }

    console.log(
        "CRT AutoTrader dashboard initialized."
    );

    console.log(
        "Trading execution is disabled."
    );

}

initializeDashboard();


// =====================================
// LIVE MARKET PRICES
// =====================================

const LIVE_REFRESH_MS = 15000;

function setConnectionStatus(isLive, text) {

    const statusEl = document.querySelector(".status");

    if (!statusEl) {
        return;
    }

    statusEl.lastChild.textContent = " " + text;

    statusEl.style.color = isLive
        ? "var(--green)"
        : "var(--red)";

    statusEl.style.borderColor = isLive
        ? "#25d99a50"
        : "#ff627d35";

    statusEl.style.background = isLive
        ? "#25d99a14"
        : "#ff627d14";
}

function formatPrice(value) {

    return "$" + Number(value).toLocaleString("en-US", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 6
    });
}

function updateScannerNotice(text) {

    const notice = document.querySelector(
        "#scanner .notice"
    );

    if (notice) {
        notice.textContent = text;
    }
}

async function refreshMarkets() {

    try {

        const response = await fetch("/api/market", {
            cache: "no-store"
        });

        const data = await response.json();

        if (!response.ok) {
            throw new Error(data.error || "Request failed");
        }

        data.markets.forEach(market => {

            const priceEl = document.getElementById(
                "price-" + market.symbol
            );

            const changeEl = document.getElementById(
                "change-" + market.symbol
            );

            if (priceEl) {
                priceEl.textContent = formatPrice(market.price);
            }

            if (changeEl) {

                if (market.changePct === null) {
                    changeEl.textContent = "No 24h data";
                    changeEl.style.color = "";
                } else {
                    const sign = market.changePct >= 0 ? "+" : "";

                    changeEl.textContent =
                        sign + market.changePct.toFixed(2) + "%";

                    changeEl.style.color =
                        market.changePct >= 0
                            ? "var(--green)"
                            : "var(--red)";
                }
            }

        });

        const time = new Date().toLocaleTimeString("en-US", {
            hour: "2-digit",
            minute: "2-digit",
            second: "2-digit"
        });

        const missingText = data.missing.length
            ? " Not found: " + data.missing.join(", ") + "."
            : "";

        setConnectionStatus(true, "Live");

        updateScannerNotice(
            "Live prices from Delta (" +
            data.source.replace("https://", "") +
            "). Updated " + time + "." +
            missingText
        );

    } catch (error) {

        console.error("Market refresh failed:", error);

        setConnectionStatus(false, "Offline");

        updateScannerNotice(
            "Market data unavailable: " + error.message
        );
    }
}

refreshMarkets();
setInterval(refreshMarkets, LIVE_REFRESH_MS);
