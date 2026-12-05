import { describe, expect, it } from "vitest";
import { INITIAL_MARKET_SELECTOR_STATE, marketSelectorFailure, marketSelectorFromSymbols } from "./marketSelector";

describe("Enhanced Signal market selector state", () => {
  it("starts in a distinct loading state before the API responds", () => {
    expect(INITIAL_MARKET_SELECTOR_STATE).toEqual({ status: "loading" });
  });

  it("exposes enabled markets and removes duplicate or blank symbols", () => {
    expect(marketSelectorFromSymbols(["BTC/USDT", "ETH/USDT", "BTC/USDT", " "])).toEqual({
      status: "ready",
      symbols: ["BTC/USDT", "ETH/USDT"],
    });
  });

  it("represents a genuine empty enabled-market configuration", () => {
    expect(marketSelectorFromSymbols([])).toEqual({ status: "empty" });
  });

  it("keeps API failures distinct from an empty configuration", () => {
    expect(marketSelectorFailure(new Error("Unable to reach the application server."))).toEqual({
      status: "error",
      message: "Unable to reach the application server.",
    });
  });

  it("provides a safe message for non-Error failures", () => {
    expect(marketSelectorFailure(null)).toEqual({
      status: "error",
      message: "Unable to load enabled markets.",
    });
  });
});
