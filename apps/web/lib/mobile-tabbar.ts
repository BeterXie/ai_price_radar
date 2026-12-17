import { PRODUCTS_PATH } from "./catalog";
import { REPORTS_PATH } from "./weekly-report";

export const RELAYS_PATH = "/relays";
export const SKILLS_PATH = "/skills";
export const TOOLS_PATH = "/tools";
export const ACCOUNT_PATH = "/account";
export const WATCHLIST_PATH = "/watchlist";
export const SHOP_SUBMIT_PATH = "/shops/submit";
export const TOTP_TOOL_PATH = "/tools/2fa";
export const JSON_TO_COCKPIT_PATH = "/tools/json-to-cockpit";
export const COMPARE_PATH = "/compare";
export const ALERTS_PATH = "/alerts";
export const GUIDES_PATH = "/guides";
export const METHODOLOGY_PATH = "/methodology";
export const ARTICLES_PATH = "/articles";
export const ADVERTISE_PATH = "/advertise";

export type MobileTabId = "home" | "quotes" | "relays" | "lab" | "tools" | "account";

export type MobileTabItem = {
  id: MobileTabId;
  href: string;
  label: string;
};

const TOOL_HUB_PREFIXES = [
  TOOLS_PATH,
  COMPARE_PATH,
  ALERTS_PATH,
  REPORTS_PATH,
  GUIDES_PATH,
  METHODOLOGY_PATH,
  ARTICLES_PATH,
  ADVERTISE_PATH,
] as const;

export function getMobileTabs(relayHubEnabled: boolean, active: MobileTabId | null = null): MobileTabItem[] {
  return [
    active === "quotes"
      ? { id: "home", href: "/", label: "首页" }
      : { id: "quotes", href: PRODUCTS_PATH, label: "报价" },
    ...(relayHubEnabled ? [{ id: "relays" as const, href: RELAYS_PATH, label: "中转站" }] : []),
    { id: "lab", href: SKILLS_PATH, label: "实验室" },
    { id: "tools", href: TOOLS_PATH, label: "工具" },
    { id: "account", href: ACCOUNT_PATH, label: "我的" },
  ];
}

function matchesPrefix(pathname: string, prefix: string): boolean {
  return pathname === prefix || pathname.startsWith(`${prefix}/`);
}

/**
 * The first slot links to the other destination when inside the quote section.
 * Returns null for standalone entry routes (e.g. `/`, `/shops/submit`) so no
 * misleading tab is marked active.
 */
export function activeMobileTab(
  pathname: string,
  queryString = "",
  relayHubEnabled = true
): MobileTabId | null {
  const path = pathname || "/";
  if (path === PRODUCTS_PATH && queryString) {
    const query = new URLSearchParams(queryString);
    // ProductCatalogPage takes the last parameter and also renders the
    // disabled relay view at this alias. Neither state is a quote listing.
    if ((query.getAll("brand").at(-1) || query.getAll("platform").at(-1)) === "中转站") {
      return relayHubEnabled ? "relays" : null;
    }
  }
  if (
    matchesPrefix(path, PRODUCTS_PATH) ||
    matchesPrefix(path, "/brands") ||
    path.startsWith("/sources/") ||
    matchesPrefix(path, "/offers")
  ) {
    return "quotes";
  }
  if (matchesPrefix(path, "/shops") && !matchesPrefix(path, SHOP_SUBMIT_PATH)) {
    return "quotes";
  }
  if (relayHubEnabled && matchesPrefix(path, RELAYS_PATH)) {
    return "relays";
  }
  if (matchesPrefix(path, SKILLS_PATH)) {
    return "lab";
  }
  if (TOOL_HUB_PREFIXES.some((prefix) => matchesPrefix(path, prefix))) {
    return "tools";
  }
  if (matchesPrefix(path, ACCOUNT_PATH) || matchesPrefix(path, WATCHLIST_PATH)) {
    return "account";
  }
  return null;
}
