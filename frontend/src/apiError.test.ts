import { describe, expect, it } from "vitest";
import { formatApiErrorPayload, getApiErrorMessage } from "./apiError";

describe("formatApiErrorPayload", () => {
  it("preserves string details", () => {
    expect(formatApiErrorPayload("  Request rejected  ")).toBe("Request rejected");
  });

  it("extracts nested detail and message fields", () => {
    expect(
      formatApiErrorPayload({
        detail: {
          message: "Entitlement check failed",
          context: { feature: "phase10_intelligence" },
        },
      }),
    ).toBe("Entitlement check failed; context: feature: phase10_intelligence");
  });

  it("formats object-shaped message fields", () => {
    expect(formatApiErrorPayload({ message: { error: "Provider unavailable" } }))
      .toBe("Provider unavailable");
  });

  it("formats arrays of validation errors", () => {
    expect(
      formatApiErrorPayload([
        { loc: ["query", "symbol"], msg: "Field required" },
        { message: "Unsupported timeframe" },
      ]),
    ).toBe("loc: query; symbol; msg: Field required; Unsupported timeframe");
  });

  it("returns null for missing or empty details", () => {
    expect(formatApiErrorPayload(null)).toBeNull();
    expect(formatApiErrorPayload(undefined)).toBeNull();
    expect(formatApiErrorPayload({ detail: "", message: null })).toBeNull();
    expect(getApiErrorMessage({}, "Request failed (HTTP 503)"))
      .toBe("Request failed (HTTP 503)");
  });

  it("never falls back to implicit object stringification", () => {
    expect(formatApiErrorPayload({ code: "UPSTREAM_FAILURE" }))
      .toBe("code: UPSTREAM_FAILURE");
    expect(formatApiErrorPayload({})).not.toBe("[object Object]");
  });
});
