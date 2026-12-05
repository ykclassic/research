import type { EntitlementSnapshot } from "./billingApi";

export type SignalNavigation = {
  label: "Signals" | "Enhanced Signal" | "Loading access…";
  page: "signals" | "enhanced-signal";
  route: "/analysis/signals" | "/analysis/signals/enhanced";
  loading: boolean;
  disabled: boolean;
};

export function getSignalNavigation(
  entitlements: EntitlementSnapshot | null,
  loading = false,
): SignalNavigation {
  if (loading) {
    return {
      label: "Loading access…",
      page: "signals",
      route: "/analysis/signals",
      loading: true,
      disabled: true,
    };
  }

  if (entitlements?.features?.enhanced_signal === true) {
    return {
      label: "Enhanced Signal",
      page: "enhanced-signal",
      route: "/analysis/signals/enhanced",
      loading: false,
      disabled: false,
    };
  }

  return {
    label: "Signals",
    page: "signals",
    route: "/analysis/signals",
    loading: false,
    disabled: false,
  };
}

export interface HistoryWriter {
  pushState(data: unknown, unused: string, url?: string | URL | null): void;
  replaceState(data: unknown, unused: string, url?: string | URL | null): void;
}

/**
 * Keep the React router state and independently mounted navigation chrome in
 * sync. The caller supplies the event dispatcher so this helper is testable
 * without a browser DOM.
 */
export function updateBrowserRoute(
  target: string,
  replace: boolean,
  currentPath: string,
  history: HistoryWriter,
  dispatch: (eventName: "popstate") => void,
): boolean {
  if (currentPath === target) return false;

  if (replace) history.replaceState({}, "", target);
  else history.pushState({}, "", target);

  dispatch("popstate");
  return true;
}
