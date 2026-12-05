import { describe, expect, it } from "vitest";
import type { EntitlementSnapshot } from "./billingApi";
import { getSignalNavigation, updateBrowserRoute } from "./navigation";

function snapshot(planId: string, enabled: boolean): EntitlementSnapshot {
  return {
    plan_id: planId,
    plan: { id: planId } as EntitlementSnapshot["plan"],
    features: { enhanced_signal: enabled },
    limits: {},
    subscription: null,
  };
}

describe("signal navigation entitlement resolution", () => {
  it.each(["pro", "premium"])("%s receives Enhanced Signal when explicitly entitled", planId => {
    expect(getSignalNavigation(snapshot(planId, true))).toMatchObject({
      label: "Enhanced Signal",
      page: "enhanced-signal",
      route: "/analysis/signals/enhanced",
      disabled: false,
    });
  });

  it("does not infer Enhanced Signal access from a paid plan name", () => {
    expect(getSignalNavigation(snapshot("pro", false))).toMatchObject({
      label: "Signals",
      page: "signals",
    });
  });

  it("Free retains Signals when Enhanced Signal is not entitled", () => {
    expect(getSignalNavigation(snapshot("free", false))).toMatchObject({
      label: "Signals",
      page: "signals",
      route: "/analysis/signals",
      disabled: false,
    });
  });

  it("does not guess access while entitlements are loading", async () => {
    let resolveEntitlements!: (value: EntitlementSnapshot) => void;
    const pending = new Promise<EntitlementSnapshot>(resolve => {
      resolveEntitlements = resolve;
    });

    expect(getSignalNavigation(null, true)).toMatchObject({
      label: "Loading access…",
      loading: true,
      disabled: true,
    });

    resolveEntitlements(snapshot("premium", true));
    const resolved = await pending;
    expect(getSignalNavigation(resolved)).toMatchObject({
      label: "Enhanced Signal",
      page: "enhanced-signal",
    });
  });
});

describe("browser route synchronization", () => {
  it("dispatches popstate after a programmatic route change", () => {
    const calls: string[] = [];
    const history = {
      pushState: (_data: unknown, _title: string, url?: string | URL | null) => calls.push(`push:${url}`),
      replaceState: (_data: unknown, _title: string, url?: string | URL | null) => calls.push(`replace:${url}`),
    };
    const events: string[] = [];

    const changed = updateBrowserRoute(
      "/analysis/signals/enhanced",
      true,
      "/analysis/signals",
      history,
      eventName => events.push(eventName),
    );

    expect(changed).toBe(true);
    expect(calls).toEqual(["replace:/analysis/signals/enhanced"]);
    expect(events).toEqual(["popstate"]);
  });

  it("does not emit a route event when the path is unchanged", () => {
    const events: string[] = [];
    const history = {
      pushState: () => { throw new Error("history should not be changed"); },
      replaceState: () => { throw new Error("history should not be changed"); },
    };

    expect(updateBrowserRoute("/dashboard", false, "/dashboard", history, eventName => events.push(eventName))).toBe(false);
    expect(events).toEqual([]);
  });
});
