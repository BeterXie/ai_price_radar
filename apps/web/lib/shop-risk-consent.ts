export const SHOP_RISK_DISMISSED_KEY = "apr:shop-risk-dismissed-date";

function resolveStorage(
  storage?: Pick<Storage, "getItem" | "setItem"> | null,
): Pick<Storage, "getItem" | "setItem"> | null {
  if (storage !== undefined) return storage;
  if (typeof window === "undefined") return null;
  return window.localStorage;
}

export function todayDateKey(now: Date = new Date()): string {
  const year = now.getFullYear();
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

export function isShopRiskDismissedToday(
  storage?: Pick<Storage, "getItem" | "setItem"> | null,
  now: Date = new Date(),
): boolean {
  try {
    const store = resolveStorage(storage);
    if (!store) return false;
    return store.getItem(SHOP_RISK_DISMISSED_KEY) === todayDateKey(now);
  } catch {
    return false;
  }
}

export function dismissShopRiskToday(
  storage?: Pick<Storage, "getItem" | "setItem"> | null,
  now: Date = new Date(),
): void {
  try {
    const store = resolveStorage(storage);
    if (!store) return;
    store.setItem(SHOP_RISK_DISMISSED_KEY, todayDateKey(now));
  } catch {
    // Ignore storage quota or private browsing errors.
  }
}

export function isSafeExternalShopUrl(url: string): boolean {
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" || parsed.protocol === "http:";
  } catch {
    return false;
  }
}

export function extractTargetHost(url: string): string {
  try {
    const parsed = new URL(url);
    if (parsed.protocol !== "https:" && parsed.protocol !== "http:") return "";
    return parsed.hostname;
  } catch {
    return "";
  }
}

export function isMiddleMouseButton(button: number): boolean {
  return button === 1;
}
