import { describe, expect, it } from "vitest";
import { paperTradePrefill } from "./PaperTradingPage";
import type { CryptoSignal } from "./api";

const signal = (overrides: Partial<CryptoSignal> = {}): CryptoSignal => ({
  signal_id: "signal-test",
  symbol: "BTC/USDT",
  signal: "BUY",
  score: 0.9,
  confidence: 0.9,
  confluence: 0.9,
  risk_reward: 2,
  risk_reward_status: "AVAILABLE",
  risk_reward_reason: null,
  structural_target: 105000,
  atr_minimum_target: 104000,
  price: 100000,
  entry_price: 100000,
  stop_loss: 99000,
  take_profit: 102000,
  atr: 1000,
  calculated_at: "2026-12-20T18:00:00Z",
  latest_candle_timestamp: "2026-12-20T17:45:00Z",
  source: "test",
  components: [],
  evidence: [],
  research_eligible: true,
  qualification_reasons: [],
  minimum_confidence: 0.82,
  minimum_risk_reward: 1.5,
  qualification_status: "QUALIFIED",
  ...overrides,
});

describe("paperTradePrefill", () => {
  it("maps qualified buy signals to a long trade with signal risk levels", () => {
    expect(paperTradePrefill(signal())).toEqual({
      symbol: "BTC/USDT",
      side: "LONG",
      stopLoss: "99000",
      takeProfit: "102000",
    });
  });

  it("maps sell signals to short trades", () => {
    expect(paperTradePrefill(signal({ signal: "STRONG_SELL" })).side).toBe("SHORT");
  });

  it("does not invent missing stop or target levels", () => {
    expect(paperTradePrefill(signal({ stop_loss: null, take_profit: null }))).toEqual({
      symbol: "BTC/USDT",
      side: "LONG",
      stopLoss: "",
      takeProfit: "",
    });
  });
});
