export type MarketSelectorState =
  | { status: "loading" }
  | { status: "ready"; symbols: string[] }
  | { status: "empty" }
  | { status: "error"; message: string };

export const INITIAL_MARKET_SELECTOR_STATE: MarketSelectorState = { status: "loading" };

export function marketSelectorFromSymbols(symbols: readonly string[]): MarketSelectorState {
  const enabledSymbols = [...new Set(
    symbols
      .filter((symbol): symbol is string => typeof symbol === "string")
      .map(symbol => symbol.trim())
      .filter(Boolean),
  )];

  return enabledSymbols.length > 0
    ? { status: "ready", symbols: enabledSymbols }
    : { status: "empty" };
}

export function marketSelectorFailure(error: unknown): MarketSelectorState {
  return {
    status: "error",
    message: error instanceof Error && error.message.trim()
      ? error.message
      : "Unable to load enabled markets.",
  };
}
