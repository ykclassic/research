import { describe, expect, it } from "vitest";
import { getPlanFeatureAvailability } from "./billingApi";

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
