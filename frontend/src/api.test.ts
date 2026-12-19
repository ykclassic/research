import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, createAIResearchReport, getSignal, getTechnicalAnalysis, login } from "./api";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("getTechnicalAnalysis", () => {
  it("requests the historical range from the backend without local filtering", async () => {
    const response = {
      symbol: "BTC/USD",
      timeframe: "1h",
      source: "twelve_data",
      calculated_at: "2026-08-29T00:00:00Z",
      latest_candle_timestamp: "2026-08-29T02:00:00Z",
      candle_count: 1,
      candles: [{ timestamp: "2026-08-29T02:00:00Z", open: 100, high: 101, low: 99, close: 100.5, volume: 10, is_complete: true }],
      current_quote: {
        symbol: "BTC/USD",
        provider_symbol: "BTC/USD",
        price: 100.75,
        currency: "USD",
        timestamp: "2026-08-29T02:01:00Z",
        source: "twelve_data",
        status: "LIVE",
        market_open: true,
        latency_ms: 100,
        error: null,
      },
      indicators: {},
      indicator_panes: [],
    };
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify(response), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    const result = await getTechnicalAnalysis("BTC/USD", "1h", 250, {
      startDate: "2026-08-01T00:00:00Z",
      endDate: "2026-08-03T23:59:59Z",
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const url = String(fetchMock.mock.calls[0][0]);
    expect(url).toContain("timeframe=1h");
    expect(url).toContain("start=2026-08-01T00%3A00%3A00Z");
    expect(url).toContain("end=2026-08-03T23%3A59%3A59Z");
    expect(url).not.toContain("limit=250");
    expect(result).toEqual(response);
  });
});

describe("createAIResearchReport", () => {
  it("sends the stored CSRF token with the report request", async () => {
    vi.stubGlobal("document", { cookie: "mr_csrf=csrf-test-token" });
    vi.stubGlobal("window", {
      sessionStorage: {
        getItem: vi.fn(() => "csrf-test-token"),
        setItem: vi.fn(),
        removeItem: vi.fn(),
      },
    });

    const response = {
      symbol: "BTC/USD",
      timeframe: "1h",
      deterministic_gate: "PASSED",
      verified_context: {},
      report: "Verified interpretation.",
      model: "gpt-5.6-luna",
    };
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify(response), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    const result = await createAIResearchReport("BTC/USD", "1h", 250, "How's BTC doing today");

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [, init] = fetchMock.mock.calls[0];
    expect((init?.headers as Headers).get("X-CSRF-Token")).toBe("csrf-test-token");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual({
      symbol: "BTC/USD",
      timeframe: "1h",
      limit: 250,
      question: "How's BTC doing today",
    });
    expect(result).toEqual(response);
  });
});


describe("getSignal", () => {
  it("uses the selected-pair endpoint rather than the legacy collection scanner", async () => {
    const response = {
      symbol: "BTC/USDT",
      signal: "BUY",
      score: 0.3,
      confidence: 0.65,
      confluence: 0.65,
      risk_reward: 2,
      risk_reward_status: "AVAILABLE",
      risk_reward_reason: null,
      structural_target: 106,
      atr_minimum_target: 107.5,
      price: 100,
      entry_price: 100,
      stop_loss: 97,
      take_profit: 106,
      atr: 2,
      calculated_at: "2026-09-18T07:00:00Z",
      latest_candle_timestamp: "2026-09-18T06:45:00Z",
      source: "kraken_public",
      components: [],
      evidence: ["test evidence"],
      research_eligible: true,
      qualification_reasons: [],
      minimum_confidence: 0.82,
      minimum_risk_reward: 1.5,
      qualification_status: "QUALIFIED",
    };
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify(response), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    const result = await getSignal("BTC/USDT", 250);

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const url = String(fetchMock.mock.calls[0][0]);
    expect(url).toContain("/api/signals/BTC%2FUSDT?limit=250");
    expect(url).not.toContain("/api/signals?limit=250");
    expect(result).toEqual(response);
  });
});


describe("API error formatting", () => {
  it("renders structured detail objects as readable messages", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({
        detail: {
          message: "Signal does not meet the configured preferences.",
          reasons: [
            "Confidence 80.0% is below the 82.0% minimum.",
            "Risk/reward 1.10 is below the 1.50 minimum.",
          ],
        },
      }), {
        status: 404,
        headers: { "Content-Type": "application/json" },
      }),
    );

    await expect(getSignal("BTC/USDT", 250)).rejects.toEqual(
      expect.objectContaining<ApiError>({
        name: "ApiError",
        status: 404,
        detail: {
          message: "Signal does not meet the configured preferences.",
          reasons: [
            "Confidence 80.0% is below the 82.0% minimum.",
            "Risk/reward 1.10 is below the 1.50 minimum.",
          ],
        },
        diagnostics: expect.objectContaining({ category: "http" }),
        message: "Signal does not meet the configured preferences. Confidence 80.0% is below the 82.0% minimum. Risk/reward 1.10 is below the 1.50 minimum.",
      }),
    );
  });
  it("never renders an arbitrary structured error as [object Object]", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({
        detail: {
          code: "SIGNAL_UNAVAILABLE",
          context: { symbol: "BTC/USDT", provider: "market-data" },
        },
      }), {
        status: 503,
        headers: { "Content-Type": "application/json" },
      }),
    );

    await expect(getSignal("BTC/USDT", 250)).rejects.toEqual(
      expect.objectContaining({
        name: "ApiError",
        status: 503,
        detail: {
          code: "SIGNAL_UNAVAILABLE",
          context: { symbol: "BTC/USDT", provider: "market-data" },
        },
        message: "code: SIGNAL_UNAVAILABLE context: symbol: BTC/USDT provider: market-data",
      }),
    );
  });

});


describe("API request diagnostics", () => {
  it("classifies transport failures without exposing request data", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Failed to fetch"));

    await expect(getSignal("BTC/USDT", 250)).rejects.toEqual(
      expect.objectContaining({
        name: "ApiError",
        status: 0,
        diagnostics: expect.objectContaining({
          category: "network",
          method: "GET",
          path: "/api/signals/BTC%2FUSDT",
          requestId: null,
        }),
      }),
    );
  });

  it("classifies malformed successful responses separately from network failures", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("<html>gateway error</html>", {
      status: 200,
      headers: { "Content-Type": "text/html" },
    }));

    await expect(getSignal("BTC/USDT", 250)).rejects.toEqual(
      expect.objectContaining({
        name: "ApiError",
        status: 200,
        diagnostics: expect.objectContaining({ category: "malformed_response", method: "GET" }),
      }),
    );
  });

  it("preserves the CSRF bootstrap failure context after a successful login response", async () => {
    vi.stubGlobal("window", {
      sessionStorage: { getItem: vi.fn(() => null), setItem: vi.fn(), removeItem: vi.fn() },
    });
    vi.stubGlobal("document", { cookie: "" });
    const fetchMock = vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(new Response(JSON.stringify({
        id: "user-1", email: "user@example.com", created_at: "2026-12-19T00:00:00Z",
      }), { status: 200, headers: { "Content-Type": "application/json" } }))
      .mockRejectedValueOnce(new TypeError("Failed to fetch"));

    await expect(login("user@example.com", "not-a-real-password")).rejects.toEqual(
      expect.objectContaining({
        name: "ApiError",
        status: 0,
        diagnostics: expect.objectContaining({ category: "network", method: "GET", path: "/api/auth/csrf" }),
      }),
    );
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});
