import "./style.css";
const API_BASE = (import.meta.env.VITE_API_BASE_URL || "https://obvious-stoat-rolexsir-91a09a0d.koyeb.app").replace(/\/$/, "");
const $ = (id) => document.getElementById(id);
const fmt = (value) => value == null ? "—" : new Intl.NumberFormat("en-US").format(value);
const dateTime = (value) => {
  if (value == null) return "—";
  const date = new Date(Number(value) * 1000);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString();
};
const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
}[c]));

async function get(path) {
  const response = await fetch(`${API_BASE}${path}`, { headers: { Accept: "application/json" }, signal: AbortSignal.timeout(15000) });
  if (!response.ok) throw new Error(`${path}: HTTP ${response.status}`);
  return response.json();
}
function setStatus(text, state) {
  $("service-status").className = `status-pill ${state}`;
  $("service-status").innerHTML = `<i></i>${escapeHtml(text)}`;
}
function renderSignals(data) {
  const signals = data?.signals || [];
  const labels = { limit_entry_waiting: "Limit waiting", paper_entry_filled: "Paper filled",
    paper_position_open: "Position open", paper_stop_loss_hit: "Stop loss hit",
    paper_target_hit: "Target hit", expired_unfilled: "Expired", stale_market_data: "Data stale" };
  const rows = signals.map((signal) => {
    const side = signal.side === "long" ? "long" : "short";
    const status = labels[signal.status] || signal.status || "Unknown";
    const grouped = Number(signal.grouped_setup_count || 1);
    return '<tr><td><strong>' + escapeHtml(signal.symbol) + '</strong>' +
      (grouped > 1 ? ' <span class="group-count">×' + grouped + '</span>' : '') + '</td>' +
      '<td><span class="side ' + side + '">' + escapeHtml(side) + '</span></td>' +
      '<td><span class="signal-state ' + escapeHtml(signal.status) + '">' + escapeHtml(status) + '</span></td>' +
      '<td>' + escapeHtml(signal.crt_midpoint) + '</td><td>' + escapeHtml(signal.entry_price) + '</td>' +
      '<td>' + escapeHtml(signal.stop_loss) + '</td><td>' + escapeHtml(signal.target_3r) + '</td>' +
      '<td>' + dateTime(signal.cisd_time) + '</td></tr>';
  });
  $("signal-rows").innerHTML = rows.length ? rows.join("") :
    '<tr><td colspan="8" class="empty">No recent CISD-confirmed Model #1 entries. The monitor will keep checking new closed candles.</td></tr>';
  const errors = data?.market_errors?.length || 0;
  const unique = Number(data?.total_unique_signal_count ?? data?.signal_count ?? 0);
  const groups = Number(data?.group_count ?? signals.length);
  $("signal-scan-status").textContent = data ? groups + " grouped · " + unique + " setups · " +
    (errors ? errors + " market errors" : "all markets scanned") : "Unavailable";
  $("signal-scan-status").className = errors ? "subtle-tag warning-text" : "subtle-tag";
  $("setup-count").textContent = data ? fmt(unique) : "—";
  $("forward-group-count").textContent = fmt(groups);
  const counts = data?.status_counts || {};
  $("forward-open-count").textContent = fmt((counts.paper_position_open || 0) + (counts.paper_entry_filled || 0));
  $("forward-pending-count").textContent = fmt(counts.limit_entry_waiting || 0);
  $("forward-closed-count").textContent = fmt((counts.paper_stop_loss_hit || 0) + (counts.paper_target_hit || 0));
  const marketRows = data?.market_stats || [];
  $("forward-market-rows").innerHTML = marketRows.length ? marketRows.map((item) => {
    const c = item.status_counts || {};
    return '<tr><td><strong>' + escapeHtml(item.symbol) + '</strong></td><td>' + fmt(item.candidate_count) +
      '</td><td>' + fmt(c.limit_entry_waiting || 0) + '</td><td>' +
      fmt((c.paper_position_open || 0) + (c.paper_entry_filled || 0)) + '</td><td>' +
      fmt(c.paper_target_hit || 0) + '</td><td>' + fmt(c.paper_stop_loss_hit || 0) +
      '</td><td>' + fmt(c.expired_unfilled || 0) + '</td></tr>';
  }).join("") : '<tr><td colspan="7" class="empty">Waiting for forward scan summary…</td></tr>';
}
let forwardRefreshRunning = false;
async function refreshForwardSignals() {
  if (forwardRefreshRunning) return;
  forwardRefreshRunning = true;
  try {
    renderSignals(await get("/signals/forward"));
  } catch {
    renderSignals(null);
    $("signal-rows").innerHTML = '<tr><td colspan="8" class="empty">Forward signal scan unavailable. The next scheduled check will retry.</td></tr>';
  } finally {
    forwardRefreshRunning = false;
  }
}
function renderMarkets(items = []) {
  $("market-rows").innerHTML = items.length ? items.map((item) => {
    const four = item.four_hour || {};
    const fifteen = item.fifteen_minute || {};
    return `<tr>
      <td><strong>${escapeHtml(item.symbol)}</strong></td>
      <td>${fmt(four.replayable_candles)}</td><td>${fmt(four.missing_candles)}</td>
      <td>${fmt(fifteen.replayable_candles)}</td><td>${fmt(fifteen.missing_candles)}</td>
      <td>${fmt(item.detected_setup_count)}</td>
    </tr>`;
  }).join("") : '<tr><td colspan="6" class="empty">No market diagnostics returned.</td></tr>';
}
function renderSpecs(data) {
  const specs = data?.specs || {};
  const entries = Object.entries(specs);
  $("spec-status").textContent = data ? `${entries.length}/5 available` : "Unavailable";
  $("spec-grid").innerHTML = entries.length ? entries.map(([symbol, spec]) => `
    <article class="spec-card">
      <div><strong>${escapeHtml(symbol)}</strong><span class="live-dot">Live metadata</span></div>
      <dl>
        <dt>Contract value</dt><dd>${escapeHtml(spec.contract_value)} ${escapeHtml(spec.contract_unit_currency)}</dd>
        <dt>Tick size</dt><dd>${escapeHtml(spec.tick_size)}</dd>
        <dt>Maker fee</dt><dd>${(Number(spec.maker_commission_rate) * 100).toFixed(3)}%</dd>
        <dt>Taker fee</dt><dd>${(Number(spec.taker_commission_rate) * 100).toFixed(3)}%</dd>
        <dt>Settlement</dt><dd>${escapeHtml(spec.settling_asset)}</dd>
      </dl>
    </article>`).join("") : '<p class="empty">Product metadata endpoint is not available yet. Contract sizing remains blocked.</p>';
  if (data?.missing_symbols?.length) {
    $("spec-grid").innerHTML += `<p class="warning-line">Missing specs: ${escapeHtml(data.missing_symbols.join(", "))}</p>`;
  }
  const unsupported = entries.filter(([, spec]) => !spec.usd_cost_model_supported).map(([symbol]) => symbol);
  if (unsupported.length) {
    $("spec-grid").innerHTML += `<p class="warning-line">USD cost/P&amp;L blocked pending settlement FX model: ${escapeHtml(unsupported.join(", "))}</p>`;
  }
}
function renderCosted(data) {
  const scenarios = data?.costed_slippage_scenarios || {};
  const entries = Object.entries(scenarios);
  $("cost-rows").innerHTML = entries.length ? entries.map(([label, value]) => `
    <tr><td><strong>${escapeHtml(label)}</strong></td><td>${fmt(value.trade_count)}</td>
    <td>${Number(value.total_net_r || 0).toFixed(2)}R</td>
    <td class="${Number(value.total_net_pnl_usd || 0) >= 0 ? "positive" : "negative"}">$ ${Number(value.total_net_pnl_usd || 0).toFixed(2)}</td>
    <td>$ ${Number(value.total_fees_usd || 0).toFixed(2)}</td>
    <td>$ ${Number(value.ending_equity_usd || 1000).toFixed(2)}</td></tr>`).join("")
    : '<tr><td colspan="6" class="empty">Costed results unavailable until every candidate market has valid Delta product metadata.</td></tr>';
  const sensitivity = data?.risk_slippage_sensitivity || {};
  const rows = Object.entries(sensitivity);
  $("sensitivity-rows").innerHTML = rows.length ? rows.map(([label, value]) => `
    <tr><td><strong>${escapeHtml(label)}</strong></td><td>${fmt(value.trade_count)}</td>
    <td>${Number(value.total_net_r || 0).toFixed(2)}R</td>
    <td class="${Number(value.total_net_pnl_usd || 0) >= 0 ? "positive" : "negative"}">$ ${Number(value.total_net_pnl_usd || 0).toFixed(2)}</td>
    <td>$ ${Number(value.total_fees_usd || 0).toFixed(2)}</td>
    <td>$ ${Number(value.ending_equity_usd || 1000).toFixed(2)}</td></tr>`).join("")
    : '<tr><td colspan="6" class="empty">Sensitivity grid unavailable.</td></tr>';
}
function renderTrades(portfolio) {
  const trades = portfolio?.trades || [];
  $("trade-rows").innerHTML = trades.length ? trades.map((trade) => {
    const events = trade.exit_events || [];
    const result = events.map((event) => escapeHtml(event.reason)).join(" + ") || "—";
    const gross = Number(trade.gross_r);
    return `<tr>
      <td><strong>${escapeHtml(trade.symbol)}</strong></td>
      <td><span class="side ${trade.side === "long" ? "long" : "short"}">${escapeHtml(trade.side)}</span></td>
      <td>${dateTime(trade.created_at)}</td><td>${dateTime(trade.filled_at)}</td>
      <td>${dateTime(trade.closed_at)}</td><td>${escapeHtml(trade.entry_price)}</td>
      <td>${result}</td><td class="${gross >= 0 ? "positive" : "negative"}">${gross.toFixed(2)}R</td>
    </tr>`;
  }).join("") : '<tr><td colspan="8" class="empty">No simulated fills in the available segments.</td></tr>';
}
async function refresh() {
  $("refresh").disabled = true;
  $("refresh").textContent = "↻ Loading";
  setStatus("Connecting", "pending");
  const health = await Promise.allSettled([get("/health")]).then((items) => items[0]);
  if (health.status === "fulfilled" && health.value.status === "healthy") {
    setStatus("API online · read-only", "good");
  } else {
    setStatus("API unavailable", "bad");
  }
  const [readiness, specs, diagnostic, forward] = await Promise.allSettled([
    get("/backtest/xrpusd/readiness"),
    get("/backtest/delta-products"),
    get("/backtest/portfolio/diagnostic"),
    get("/signals/forward"),
  ]);
  if (readiness.status === "fulfilled") {
    const ready = readiness.value.status === "ready";
    $("history-status").textContent = ready ? "Ready" : "Gaps found";
    const frames = readiness.value.timeframes || [];
    const gaps = frames.reduce((sum, frame) => sum + Number(frame.missing_candles || 0), 0);
    $("history-caption").textContent = `${fmt(gaps)} missing candles · XRPUSD`;
  } else {
    $("history-status").textContent = "Unavailable";
    $("history-caption").textContent = "Readiness endpoint not reachable";
  }
  if (specs.status === "fulfilled") renderSpecs(specs.value);
  else renderSpecs(null);
  if (forward.status === "fulfilled") renderSignals(forward.value);
  else { renderSignals(null); $("signal-rows").innerHTML = '<tr><td colspan="8" class="empty">Forward signal endpoint is not reachable.</td></tr>'; }
  if (diagnostic.status === "fulfilled") {
    const data = diagnostic.value;
    const markets = data.markets || [];
    const portfolio = data.portfolio || {};
    renderMarkets(markets);
    renderTrades(portfolio);
    renderCosted(data);
    $("markets-count").textContent = fmt(markets.length || 5);
    $("trade-count").textContent = fmt(portfolio.trade_count || 0);
    $("coverage-status").textContent = data.full_history_complete ? "Complete history" : "Partial history";
    $("coverage-status").className = data.full_history_complete ? "subtle-tag good-text" : "subtle-tag warning-text";
    $("notice").innerHTML = data.full_history_complete
      ? "<strong>Research only:</strong> History is gap-free for the loaded ranges. Trades shown are still gross price-based R, before verified fees and slippage."
      : "<strong>Partial data:</strong> One or more market/timeframe series has missing candles. Signals are isolated to contiguous segments; this is not a complete 12-month performance result.";
  } else {
    $("coverage-status").textContent = "Diagnostic unavailable";
    $("market-rows").innerHTML = '<tr><td colspan="6" class="empty">Portfolio diagnostic endpoint is not deployed or the database is unavailable.</td></tr>';
    $("trade-rows").innerHTML = '<tr><td colspan="8" class="empty">No trade data available.</td></tr>';
    renderCosted(null);
    $("trade-count").textContent = "—";
  }
  $("last-updated").textContent = `Last checked ${new Date().toLocaleTimeString()}`;
  $("refresh").disabled = false;
  $("refresh").textContent = "↻ Refresh";
}
$("refresh").addEventListener("click", refresh);
refresh();
setInterval(refreshForwardSignals, 60_000);
