import { describe, expect, it, vi } from "vitest";
import { getEntitlementsWithRetry, getPlanFeatureAvailability } from "./billingApi";

describe("billing plan feature availability", () => {
  it("reports explicitly enabled features as included", () => {
    expect(getPlanFeatureAvailability({ features: { enhanced_signal: true } }, "enhanced_signal")).toBe("included");
  });

  it("reports explicitly disabled features as not included", () => {
    expect(getPlanFeatureAvailability({ features: { enhanced_signal: false } }, "enhanced_signal")).toBe("not-included");
  });

  it("does not infer availability when the API omitted the feature matrix", () => {
    expect(getPlanFeatureAvailability({}, "enhanced_signal")).toBe("unavailable");
    expect(getPlanFeatureAvailability({ features: {} }, "enhanced_signal")).toBe("unavailable");
  });
});

describe("asynchronous entitlement loading", () => {
  it("retries a transient entitlement API failure before resolving", async () => {
    const response = {
      plan_id: "pro",
      plan: { id: "pro", name: "Pro" },
      features: { enhanced_signal: true },
      limits: {},
      subscription: null,
    };
    const fetchMock = vi.fn()
      .mockRejectedValueOnce(new Error("temporary network failure"))
      .mockResolvedValueOnce(new Response(JSON.stringify(response), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }));
    vi.stubGlobal("fetch", fetchMock);

    try {
      await expect(getEntitlementsWithRetry(2, 0)).resolves.toMatchObject({
        plan_id: "pro",
        features: { enhanced_signal: true },
      });
      expect(fetchMock).toHaveBeenCalledTimes(2);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("resolves the entitlement snapshot from the billing API", async () => {
    const response = {
      plan_id: "premium",
      plan: { id: "premium", name: "Premium / Professional" },
      features: { enhanced_signal: true },
      limits: {},
      subscription: null,
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(response), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    try {
      await expect(getEntitlementsWithRetry(1)).resolves.toMatchObject({
        plan_id: "premium",
        features: { enhanced_signal: true },
      });
      expect(fetchMock).toHaveBeenCalledTimes(1);
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

describe("billing read request timeout", () => {
  it("fails a stalled entitlement read within the configured timeout", async () => {
    vi.useFakeTimers();
    const fetchMock = vi.fn((_input: RequestInfo | URL, init?: RequestInit) =>
      new Promise<Response>((_resolve, reject) => {
        init?.signal?.addEventListener("abort", () => {
          const error = new Error("Aborted");
          error.name = "AbortError";
          reject(error);
        }, { once: true });
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    try {
      const pending = getEntitlementsWithRetry(1, 0);
      // Attach the rejection handler before advancing the timer. Otherwise
      // Vitest can observe the expected abort rejection as temporarily unhandled.
      const rejection = expect(pending).rejects.toThrow("timed out after 20 seconds");
      await vi.advanceTimersByTimeAsync(20_000);
      await rejection;
      expect(fetchMock).toHaveBeenCalledTimes(1);
    } finally {
      vi.unstubAllGlobals();
      vi.useRealTimers();
    }
  });
});
