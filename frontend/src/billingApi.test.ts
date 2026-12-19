import { describe, expect, it, vi } from "vitest";
import { ApiError } from "./api";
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


describe("entitlement API diagnostics", () => {
  it("retains safe request context after entitlement retries are exhausted", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    const fetchMock = vi.fn().mockRejectedValue(new TypeError("Failed to fetch"));
    vi.stubGlobal("fetch", fetchMock);

    try {
      await expect(getEntitlementsWithRetry(2, 0)).rejects.toEqual(
        expect.objectContaining<ApiError>({
          name: "ApiError",
          status: 0,
          diagnostics: expect.objectContaining({
            category: "network",
            method: "GET",
            path: "/billing/entitlements",
          }),
        }),
      );
      expect(fetchMock).toHaveBeenCalledTimes(2);
      expect(warn).toHaveBeenCalled();
      expect(JSON.stringify(warn.mock.calls)).not.toContain("Failed to fetch");
    } finally {
      vi.unstubAllGlobals();
      warn.mockRestore();
    }
  });
});
