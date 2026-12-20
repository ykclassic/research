import { FormEvent, useCallback, useEffect, useState } from "react";
import { AlertTriangle, RefreshCw, ShieldCheck, XCircle } from "lucide-react";
import {
  ApiError,
  closeSimulationTrade,
  createSimulationAccount,
  getQuotes,
  getSimulationAccounts,
  getSimulationTrades,
  openSimulationTrade,
  Quote,
  SimulationAccount,
  SimulationTrade,
  User,
  CryptoSignal,
} from "./api";

export function paperTradePrefill(
  signal: Pick<CryptoSignal, "symbol" | "signal" | "stop_loss" | "take_profit">,
): { symbol: string; side: "LONG" | "SHORT"; stopLoss: string; takeProfit: string } {
  return {
    symbol: signal.symbol,
    side: signal.signal === "SELL" || signal.signal === "STRONG_SELL" ? "SHORT" : "LONG",
    stopLoss: signal.stop_loss == null ? "" : String(signal.stop_loss),
    takeProfit: signal.take_profit == null ? "" : String(signal.take_profit),
  };
}

function amount(value: string, currency: string): string {
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  if (currency === "USDT") {
    return new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(number) + " USDT";
  }
  return new Intl.NumberFormat(undefined, { style: "currency", currency, maximumFractionDigits: 2 }).format(number);
}

export default function PaperTradingPage({
  user,
  onLogout,
  setPage,
  initialSignal,
  onInitialSignalApplied,
}: {
  user: User;
  onLogout: () => void;
  setPage: (page: "market" | "signals" | "portfolio") => void;
  initialSignal?: CryptoSignal | null;
  onInitialSignalApplied?: () => void;
}) {
  const [accounts, setAccounts] = useState<SimulationAccount[]>([]);
  const [accountId, setAccountId] = useState("");
  const [trades, setTrades] = useState<SimulationTrade[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [currency, setCurrency] = useState("USDT");
  const [initialEquity, setInitialEquity] = useState("");
  const [symbol, setSymbol] = useState("BTC/USDT");
  const [side, setSide] = useState<"LONG" | "SHORT">("LONG");
  const [quantity, setQuantity] = useState("");
  const [stopLoss, setStopLoss] = useState("");
  const [takeProfit, setTakeProfit] = useState("");
  const [reviewedQuote, setReviewedQuote] = useState<Quote | null>(null);
  const [tradeIdempotencyKey, setTradeIdempotencyKey] = useState<string | null>(null);
  const [signalPrefill, setSignalPrefill] = useState<CryptoSignal | null>(null);

  const selectedAccount = accounts.find((account) => account.account_id === accountId) ?? null;

  useEffect(() => {
    if (!initialSignal) return;
    setSignalPrefill(initialSignal);
    const prefill = paperTradePrefill(initialSignal);
    setSymbol(prefill.symbol);
    setSide(prefill.side);
    setStopLoss(prefill.stopLoss);
    setTakeProfit(prefill.takeProfit);
    setReviewedQuote(null);
    setTradeIdempotencyKey(null);
    onInitialSignalApplied?.();
  }, [initialSignal, onInitialSignalApplied]);

  const load = useCallback(async (force = false) => {
    try {
      setError(null);
      if (force) setRefreshing(true);
      const nextAccounts = await getSimulationAccounts();
      setAccounts(nextAccounts);
      const nextAccountId = nextAccounts.some((account) => account.account_id === accountId)
        ? accountId
        : nextAccounts[0]?.account_id ?? "";
      setAccountId(nextAccountId);
      setTrades(nextAccountId ? await getSimulationTrades(nextAccountId) : []);
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) {
        onLogout();
        return;
      }
      setError(cause instanceof Error ? cause.message : "Unable to load paper-trading data.");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [accountId, onLogout]);

  useEffect(() => {
    void load();
  }, [load]);

  const refreshTrades = async (nextAccountId = accountId) => {
    if (!nextAccountId) {
      setTrades([]);
      return;
    }
    setTrades(await getSimulationTrades(nextAccountId));
  };

  const createAccount = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const account = await createSimulationAccount({
        currency,
        initial_equity: initialEquity,
      });
      setInitialEquity("");
      await load(true);
      setAccountId(account.account_id);
      setTrades(await getSimulationTrades(account.account_id));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to create the simulation account.");
    } finally {
      setBusy(false);
    }
  };

  const reviewTrade = async () => {
    setBusy(true);
    setError(null);
    setReviewedQuote(null);
    try {
      const normalized = symbol.trim().toUpperCase();
      const quotes = await getQuotes([normalized], true);
      const quote = quotes.find((item) => item.symbol === normalized);
      const observedAt = quote?.provider_timestamp ?? quote?.timestamp;
      const age = observedAt ? (Date.now() - new Date(observedAt).getTime()) / 1000 : Infinity;
      if (!quote || quote.status !== "LIVE" || quote.freshness_status !== "FRESH" ||
          quote.price == null || quote.price <= 0 || !quote.source ||
          !Number.isFinite(age) || age < -2 || age > 15) {
        throw new Error("A fresh LIVE provider quote is required. Refresh the market data and review again.");
      }
      setReviewedQuote(quote);
      setTradeIdempotencyKey((current) => current ?? "pf-paper-" + crypto.randomUUID());
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to retrieve a fresh review price.");
    } finally {
      setBusy(false);
    }
  };

  const submitTrade = async (event: FormEvent) => {
    event.preventDefault();
    if (!selectedAccount || !reviewedQuote?.price || !tradeIdempotencyKey) return;
    const confirmation = [
      "Confirm paper trade?",
      symbol.toUpperCase() + " · " + side,
      "Reviewed provider price: " + reviewedQuote.price,
      "Quantity: " + quantity,
      "Stop loss: " + stopLoss,
      "Take profit: " + takeProfit,
      "This creates a simulated trade only.",
    ].join("\n");
    if (!window.confirm(confirmation)) return;
    setBusy(true);
    setError(null);
    try {
      await openSimulationTrade({
        account_id: selectedAccount.account_id,
        symbol: symbol.trim().toUpperCase(),
        side,
        quantity,
        expected_entry_price: String(reviewedQuote.price),
        stop_loss: stopLoss,
        take_profit: takeProfit,
        idempotency_key: tradeIdempotencyKey,
      });
      setQuantity("");
      setStopLoss("");
      setTakeProfit("");
      setReviewedQuote(null);
      setTradeIdempotencyKey(null);
      await refreshTrades(selectedAccount.account_id);
      await load(true);
    } catch (cause) {
      setReviewedQuote(null);
      setError(cause instanceof Error ? cause.message : "Paper trade was not opened.");
    } finally {
      setBusy(false);
    }
  };

  const closeTrade = async (trade: SimulationTrade) => {
    if (!window.confirm("Close this paper trade at the latest provider reference price?")) return;
    setBusy(true);
    setError(null);
    try {
      await closeSimulationTrade(trade.trade_id);
      await refreshTrades();
      await load(true);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Paper trade could not be closed.");
    } finally {
      setBusy(false);
    }
  };

  const openTrades = trades.filter((trade) => trade.status === "OPEN");
  const closedTrades = trades.filter((trade) => trade.status === "CLOSED");
  const invalidateReview = () => {
    setReviewedQuote(null);
    setTradeIdempotencyKey(null);
  };

  return (
    <div className="app">
      <header className="topbar">
        <div>
          <div className="eyebrow">ProfitForge · Execution</div>
          <h1>Paper Trading</h1>
        </div>
        <nav className="main-nav" aria-label="Application sections">
          <button className="nav-button" onClick={() => setPage("market")}>Market Data</button>
          <button className="nav-button" onClick={() => setPage("signals")}>Signals</button>
          <button className="nav-button" onClick={() => setPage("portfolio")}>Portfolio</button>
          <button className="nav-button active" aria-current="page">Paper Trading</button>
        </nav>
        <div className="topbar-actions">
          <span className="user-email">{user.email}</span>
          <button className="logout" onClick={onLogout}>Sign out</button>
        </div>
      </header>

      <main>
        <section className="hero">
          <div>
            <div className="eyebrow">Simulation only · No broker connection</div>
            <h2>Execute and track simulated trades.</h2>
            <p>Paper orders use a fresh provider reference price. They never reach an exchange or broker.</p>
          </div>
          <div className="hero-stat">
            <ShieldCheck size={20} />
            <strong>{openTrades.length}</strong>
            <span>open paper trades</span>
          </div>
        </section>

        {error && <div className="error" role="alert"><AlertTriangle size={17} />{error}</div>}

        <section className="panel">
          <div className="panel-head">
            <div><h3>Simulation account</h3><span>Starting capital must be entered explicitly.</span></div>
            <button className="refresh" onClick={() => void load(true)} disabled={refreshing || busy}>
              <RefreshCw size={15} />{refreshing ? "Refreshing" : "Refresh"}
            </button>
          </div>
          {loading ? <div className="empty">Loading simulation accounts…</div> : (
            <>
              {accounts.length > 0 && (
                <div className="inline-form">
                  <label>
                    Active account
                    <select value={accountId} onChange={(event) => {
                      const next = event.target.value;
                      setAccountId(next);
                      invalidateReview();
                      void refreshTrades(next).catch((cause) => setError(cause instanceof Error ? cause.message : "Unable to load trades."));
                    }}>
                      {accounts.map((account) => (
                        <option key={account.account_id} value={account.account_id}>
                          {account.currency} · {amount(account.current_equity, account.currency)} · {account.status}
                        </option>
                      ))}
                    </select>
                  </label>
                  {selectedAccount && <div className="metadata">
                    <div><span>Initial equity</span><strong>{amount(selectedAccount.initial_equity, selectedAccount.currency)}</strong></div>
                    <div><span>Realized account equity</span><strong>{amount(selectedAccount.current_equity, selectedAccount.currency)}</strong></div>
                    <div><span>Account version</span><strong>{selectedAccount.account_version}</strong></div>
                  </div>}
                </div>
              )}
              <form className="inline-form" onSubmit={createAccount}>
                <label>Currency
                  <select value={currency} onChange={(event) => setCurrency(event.target.value)}>
                    <option value="USD">USD</option><option value="EUR">EUR</option>
                    <option value="GBP">GBP</option><option value="JPY">JPY</option>
                    <option value="CAD">CAD</option><option value="CHF">CHF</option>
                    <option value="NGN">NGN</option><option value="USDT">USDT</option>
                  </select>
                </label>
                <label>Starting balance
                  <input type="number" min="0.0000000001" step="any" required value={initialEquity}
                    onChange={(event) => setInitialEquity(event.target.value)} placeholder="Enter starting equity" />
                </label>
                <button type="submit" disabled={busy || !initialEquity}>Create / initialize account</button>
              </form>
            </>
          )}
        </section>

        {selectedAccount && (
          <section className="panel">
            <div className="panel-head">
              <div><h3>Open a paper trade</h3><span>Entry is taken from the server-side provider quote, not a client-supplied price.</span></div>
            </div>
            {signalPrefill && (
              <div className="eligibility" role="status">
                <ShieldCheck size={16} />
                <div>
                  <strong>Signal details loaded: {signalPrefill.symbol} · {signalPrefill.signal}</strong>
                  <span>Stop loss and take profit were prefilled from the qualified signal. Enter position quantity, review a fresh provider price, and confirm the simulated trade.</span>
                </div>
              </div>
            )}
            <form className="inline-form" onSubmit={submitTrade}>
              <label>Symbol
                <input value={symbol} onChange={(event) => { setSymbol(event.target.value); invalidateReview(); }} required maxLength={32} />
              </label>
              <label>Direction
                <select value={side} onChange={(event) => { setSide(event.target.value as "LONG" | "SHORT"); invalidateReview(); }}>
                  <option value="LONG">Long</option><option value="SHORT">Short</option>
                </select>
              </label>
              <label>Quantity
                <input type="number" min="0.0000000001" step="any" value={quantity}
                  onChange={(event) => { setQuantity(event.target.value); invalidateReview(); }} required />
              </label>
              <label>Stop loss
                <input type="number" min="0.0000000001" step="any" value={stopLoss}
                  onChange={(event) => { setStopLoss(event.target.value); invalidateReview(); }} required />
              </label>
              <label>Take profit
                <input type="number" min="0.0000000001" step="any" value={takeProfit}
                  onChange={(event) => { setTakeProfit(event.target.value); invalidateReview(); }} required />
              </label>
              <button type="button" onClick={() => void reviewTrade()} disabled={busy || !quantity || !stopLoss || !takeProfit}>
                Review live price
              </button>
              {reviewedQuote && (
                <div className="eligibility">
                  <ShieldCheck size={16} />
                  <div>
                    <strong>Review before confirmation: {reviewedQuote.symbol} · {reviewedQuote.price}</strong>
                    <span>Source: {reviewedQuote.source} · Observed: {new Date(reviewedQuote.provider_timestamp ?? reviewedQuote.timestamp ?? "").toLocaleString()}</span>
                    <span>Server will reject submission if its fresh price differs by more than 0.05%.</span>
                  </div>
                  <button type="submit" disabled={busy}>Confirm &amp; open simulated trade</button>
                </div>
              )}
            </form>
            <div className="eligibility">
              <ShieldCheck size={16} />
              <div>
                <strong>Server-side controls</strong>
                <span>0.75% maximum risk per trade; 2% aggregate open risk; 1x maximum gross notional exposure; maximum five open trades; minimum 2:1 reward/risk.</span>
                <span>Account currency must match the instrument quote currency; no FX conversion is performed.</span>
                <span>Pricing model: provider reference price, no fees or slippage. This is not an exchange execution simulation.</span>
              </div>
            </div>
          </section>
        )}

        <section className="panel">
          <div className="panel-head"><div><h3>Open positions</h3><span>Manual close only in this release stage.</span></div></div>
          {openTrades.length === 0 ? <div className="empty">No open paper trades.</div> : (
            <div className="quotes">
              {openTrades.map((trade) => (
                <div className="quote-row" key={trade.trade_id}>
                  <div className="symbol">{trade.symbol}</div>
                  <div>{trade.side} · {trade.quantity}</div>
                  <div>Entry {trade.entry_price}</div>
                  <div>SL {trade.stop_loss} · TP {trade.take_profit}</div>
                  <div className="timestamp">{trade.quote_source} · {new Date(trade.quote_observed_at).toLocaleString()}</div>
                  <button className="icon-button danger" disabled={busy} onClick={() => void closeTrade(trade)}>
                    <XCircle size={15} /> Close
                  </button>
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="panel">
          <div className="panel-head"><div><h3>Trade history</h3><span>Closed trades and realized P&amp;L.</span></div></div>
          {closedTrades.length === 0 ? <div className="empty">No closed paper trades.</div> : (
            <div className="quotes">
              {closedTrades.map((trade) => (
                <div className="quote-row" key={trade.trade_id}>
                  <div className="symbol">{trade.symbol}</div>
                  <div>{trade.side} · {trade.quantity}</div>
                  <div>Entry {trade.entry_price}</div>
                  <div>Exit {trade.exit_price ?? "—"}</div>
                  <strong>Realized P&amp;L {trade.realized_pnl ?? "—"} {selectedAccount?.currency}</strong>
                  <div className="timestamp">{trade.closed_at ? new Date(trade.closed_at).toLocaleString() : "—"}</div>
                </div>
              ))}
            </div>
          )}
        </section>
        <footer>Paper-trading only. Stop-loss and take-profit values are stored as trade parameters; automatic trigger monitoring is not yet enabled. No live trading is available from this interface.</footer>
      </main>
    </div>
  );
}
