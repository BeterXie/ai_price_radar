import { canonicalProductSlug } from "./catalog";
import type {
  AuthSessionState,
  CouponClaimResponse,
  CouponDropStatus,
  QQBotBindingStartResponse,
  UserBotBinding,
  UserCouponListOut,
  UserProfileResponse,
  UserRelayItem,
  UserRelayListOut,
  UserRelayUpdateInput,
  UserShopItem,
  UserShopListOut,
  UserTotpEntry,
  UserTotpListOut,
} from "./types";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL || "";

/**
 * Broadcast whenever the signed-in session changes (login, logout, QQ callback)
 * so shell components such as the site header refresh without a page reload.
 */
export const AUTH_CHANGE_EVENT = "ai-price-radar:auth-change";
export const AUTH_SWITCH_EVENT = "ai-price-radar:auth-switch";
export const AUTH_EPOCH_STORAGE_KEY = "apr:auth-epoch";

function broadcastAuthChange(options?: { accountSwitched?: boolean }): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new Event(AUTH_CHANGE_EVENT));
  if (options?.accountSwitched !== false) {
    window.dispatchEvent(new Event(AUTH_SWITCH_EVENT));
    try {
      window.localStorage.setItem(AUTH_EPOCH_STORAGE_KEY, `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`);
    } catch {
      // Ignore storage unavailability in private browsing.
    }
  }
}

async function jsonFetch<T>(path: string, options?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(options?.headers || {}),
    },
    credentials: "include", // send cookies
  });
  if (!res.ok) {
    let errorDetail = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (data?.detail) errorDetail = data.detail;
      else if (data?.message) errorDetail = data.message;
    } catch {
      // ignore
    }
    throw new Error(errorDetail);
  }
  return (await res.json()) as T;
}

export function requestTimeout(ms: number): AbortSignal {
  if (typeof AbortSignal !== "undefined" && typeof AbortSignal.timeout === "function") return AbortSignal.timeout(ms);
  const controller = new AbortController();
  setTimeout(() => controller.abort(new DOMException("请求超时", "TimeoutError")), ms);
  return controller.signal;
}

export async function fetchAuthMe(): Promise<AuthSessionState> {
  return jsonFetch<AuthSessionState>("/api/v1/auth/me", { signal: requestTimeout(10000) });
}

export async function requestEmailLoginCode(email: string): Promise<{ success: boolean; retry_after: number; message: string }> {
  return jsonFetch("/api/v1/auth/email/code", {
    method: "POST",
    signal: requestTimeout(20000),
    body: JSON.stringify({ email }),
  });
}

export async function verifyEmailLoginCode(email: string, code: string): Promise<AuthSessionState> {
  const session = await jsonFetch<AuthSessionState>("/api/v1/auth/email/verify", {
    method: "POST",
    signal: requestTimeout(20000),
    body: JSON.stringify({ email, code }),
  });
  if (session?.authenticated) {
    broadcastAuthChange();
  }
  return session;
}

export async function logout(): Promise<void> {
  await jsonFetch("/api/v1/auth/logout", { method: "POST" });
  // Drop the per-account watchlist cache so the next visitor to this browser
  // cannot see the previous user's list.
  clearCurrentUserWatchlistCache();
  broadcastAuthChange();
}

/** Email + password login for accounts that have set a password. */
export async function loginWithPassword(email: string, password: string): Promise<AuthSessionState> {
  const session = await jsonFetch<AuthSessionState>("/api/v1/auth/password/login", {
    method: "POST",
    signal: requestTimeout(20000),
    body: JSON.stringify({ email, password }),
  });
  if (session?.authenticated) {
    broadcastAuthChange();
  }
  return session;
}

export interface PasswordUpdateResult {
  success: boolean;
  message: string;
  has_password: boolean;
}

/**
 * Set a login password (first time, e.g. right after the first email-code
 * login) or change the existing one (requires current_password).
 */
export async function setAccountPassword(input: {
  password: string;
  current_password?: string;
}): Promise<PasswordUpdateResult> {
  const result = await jsonFetch<PasswordUpdateResult>("/api/v1/user/password", {
    method: "POST",
    body: JSON.stringify(input),
  });
  if (result?.success) {
    // Password update does not change the signed-in account identity.
    broadcastAuthChange({ accountSwitched: false });
  }
  return result;
}

/**
 * Removes cached watchlist entries for the account that just logged out.
 * Kept here (rather than importing the component) to avoid a circular import.
 */
function clearCurrentUserWatchlistCache(): void {
  if (typeof window === "undefined") return;
  try {
    // Only clear mirrored cloud caches; never wipe claimed-pending guest entries
    // whose upload has not yet been confirmed by the server.
    const prefixes = [
      "ai-price-radar:watchlist:v1:user:",
      "apr:2fa-vault:v1:user:",
    ];
    const keysToRemove: string[] = [];
    for (let index = 0; index < window.localStorage.length; index += 1) {
      const key = window.localStorage.key(index);
      if (key && prefixes.some((prefix) => key.startsWith(prefix))) keysToRemove.push(key);
    }
    keysToRemove.forEach((key) => window.localStorage.removeItem(key));
    window.dispatchEvent(new Event("ai-price-radar:watchlist-change"));
    window.dispatchEvent(new Event("apr:2fa-change"));
  } catch {
    // Storage may be unavailable (private mode); nothing to clean.
  }
}

export async function fetchUserProfile(): Promise<UserProfileResponse> {
  return jsonFetch<UserProfileResponse>("/api/v1/user/profile");
}

export async function startQQBotBinding(): Promise<QQBotBindingStartResponse> {
  return jsonFetch<QQBotBindingStartResponse>("/api/v1/user/notifications/qq/start", {
    method: "POST",
  });
}

export async function checkQQBotBinding(sessionId: string): Promise<{ status: string; bind_code: string; target_id?: string; message?: string }> {
  return jsonFetch(`/api/v1/user/notifications/qq/status?session_id=${encodeURIComponent(sessionId)}`);
}

export async function updateQQNotificationPreferences(data: {
  is_active?: boolean;
  notify_price_drop?: boolean;
  notify_price_hike?: boolean;
}): Promise<UserBotBinding> {
  return jsonFetch<UserBotBinding>("/api/v1/user/notifications/qq", {
    method: "PUT",
    body: JSON.stringify(data),
  });
}

export async function unbindQQBot(): Promise<void> {
  await jsonFetch("/api/v1/user/notifications/qq", {
    method: "DELETE",
  });
}

export async function bindCurrentLoggedInQQ(): Promise<{ success: boolean; binding: UserBotBinding }> {
  return jsonFetch("/api/v1/user/notifications/qq/bind-current", {
    method: "POST",
  });
}

export interface UserSubscriptionItem {
  id: number;
  product_slug: string;
  product_name: string;
  platform: string;
  target_price: string | null;
  current_min_price: string | null;
  current_currency: string;
  stock_count: number;
  notify_email: boolean;
  notify_bot: boolean;
  created_at: string;
  updated_at: string;
}

export interface UserSubscriptionListResponse {
  items: UserSubscriptionItem[];
  count: number;
  email_bound: boolean;
  bot_bound: boolean;
}

function subscriptionOptions(expectedUserId?: number, timeout = 10000): RequestInit {
  return { headers: expectedUserHeaders(expectedUserId), signal: requestTimeout(timeout) };
}

export async function fetchUserSubscriptions(expectedUserId?: number): Promise<UserSubscriptionListResponse> {
  const data = await jsonFetch<UserSubscriptionListResponse>("/api/v1/user/subscriptions", subscriptionOptions(expectedUserId));
  const bySlug = new Map<string, UserSubscriptionItem>();
  for (const item of data.items) {
    const slug = canonicalProductSlug(item.product_slug);
    if (!bySlug.has(slug) || item.product_slug === slug) bySlug.set(slug, item);
  }
  const items = [...bySlug].map(([slug, item]) => ({ ...item, product_slug: slug }));
  return { ...data, items, count: items.length };
}

export interface UserSubscriptionSaveInput {
  product_slug: string;
  create_only?: boolean;
  target_price?: string | null;
  notify_email?: boolean;
  notify_bot?: boolean;
}

type SubscriptionChanges = Omit<UserSubscriptionSaveInput, "product_slug" | "create_only">;

// A timed-out write may already have committed. Check the original account
// once instead of repeating the mutation or claiming that it failed.
async function writeReminder<T>(
  slug: string,
  expectedUserId: number | undefined,
  request: () => Promise<T>,
  reconcile: (current?: UserSubscriptionItem) => T | undefined,
): Promise<T> {
  try {
    return await request();
  } catch (error) {
    // These mutations only use our own deadline. Older browsers report a
    // controller abort as AbortError even when a timeout reason is supplied.
    if (!(error instanceof DOMException && ["TimeoutError", "AbortError"].includes(error.name))) throw error;
    if (expectedUserId !== undefined) {
      const cloud = await fetchUserSubscriptions(expectedUserId).catch(() => null);
      if (cloud) {
        const result = reconcile(cloud.items.find(item => item.product_slug === slug));
        if (result !== undefined) return result;
      }
    }
    throw new Error("请求超时，尚未确认结果。请刷新清单核对后再试。");
  }
}

/** Full replacement unless create_only is set. Use PATCH for individual settings. */
export async function saveUserSubscription(payload: UserSubscriptionSaveInput, expectedUserId?: number): Promise<UserSubscriptionItem> {
  const slug = canonicalProductSlug(payload.product_slug);
  return writeReminder(slug, expectedUserId, () => jsonFetch<UserSubscriptionItem>("/api/v1/user/subscriptions", {
    ...subscriptionOptions(expectedUserId, 15000),
    method: "POST",
    body: JSON.stringify({ ...payload, product_slug: slug }),
  }), current => payload.create_only ? current : undefined);
}

export async function updateUserSubscription(
  productSlug: string,
  changes: SubscriptionChanges,
  expectedUserId?: number,
): Promise<UserSubscriptionItem> {
  const slug = canonicalProductSlug(productSlug);
  return writeReminder(slug, expectedUserId, () => jsonFetch<UserSubscriptionItem>(`/api/v1/user/subscriptions/${encodeURIComponent(slug)}`, {
    ...subscriptionOptions(expectedUserId, 15000),
    method: "PATCH",
    body: JSON.stringify(changes),
  }), current => {
    if (!current) return;
    if (changes.notify_email !== undefined && current.notify_email !== changes.notify_email) return;
    if (changes.notify_bot !== undefined && current.notify_bot !== changes.notify_bot) return;
    if (changes.target_price !== undefined && current.target_price !== changes.target_price) {
      if (current.target_price === null || changes.target_price === null || Number(current.target_price) !== Number(changes.target_price)) return;
    }
    return current;
  });
}

export async function deleteUserSubscription(productSlug: string, expectedUserId?: number): Promise<{ success: boolean }> {
  const slug = canonicalProductSlug(productSlug);
  return writeReminder(slug, expectedUserId, () => jsonFetch<{ success: boolean }>(`/api/v1/user/subscriptions/${encodeURIComponent(slug)}`, {
    ...subscriptionOptions(expectedUserId, 15000),
    method: "DELETE",
  }), current => current ? undefined : { success: true });
}

export async function fetchUserCoupons(): Promise<UserCouponListOut> {
  return jsonFetch<UserCouponListOut>("/api/v1/user/coupons");
}

export async function redeemCoupon(code: string): Promise<CouponClaimResponse> {
  return jsonFetch<CouponClaimResponse>("/api/v1/user/coupons/redeem", {
    method: "POST",
    body: JSON.stringify({ code }),
  });
}

export async function claimLuckyDrop(claimToken: string): Promise<CouponClaimResponse> {
  return jsonFetch<CouponClaimResponse>("/api/v1/user/coupons/claim-drop", {
    method: "POST",
    body: JSON.stringify({ claim_token: claimToken }),
  });
}

export async function fetchCouponDropStatus(): Promise<CouponDropStatus> {
  return jsonFetch<CouponDropStatus>("/api/v1/user/coupons/drop-status");
}

export async function recordCouponDropTrigger(page?: string): Promise<{ success: boolean; eligible: boolean; claim_token: string }> {
  return jsonFetch<{ success: boolean; eligible: boolean; claim_token: string }>("/api/v1/user/coupons/record-drop-trigger", {
    method: "POST",
    body: JSON.stringify({ page: page || "" }),
  });
}

// ---------------------------------------------------------------------------
// 2FA Vault (cloud sync)
// ---------------------------------------------------------------------------

function expectedUserHeaders(expectedUserId?: number): Record<string, string> {
  if (expectedUserId === undefined) return {};
  return { "X-Expected-User-Id": String(expectedUserId) };
}

export async function fetchUserTotpEntries(expectedUserId?: number): Promise<UserTotpListOut> {
  return jsonFetch<UserTotpListOut>("/api/v1/user/2fa", {
    headers: expectedUserHeaders(expectedUserId),
  });
}

export async function saveUserTotpEntry(
  input: {
    name: string;
    issuer?: string;
    secret: string;
    digits?: 6 | 8;
    period?: number;
    note?: string;
  },
  expectedUserId?: number,
): Promise<UserTotpEntry> {
  return jsonFetch<UserTotpEntry>("/api/v1/user/2fa", {
    method: "POST",
    headers: expectedUserHeaders(expectedUserId),
    body: JSON.stringify(input),
  });
}

export async function syncUserTotpEntries(
  entries: {
    name: string;
    issuer?: string;
    secret: string;
    digits?: 6 | 8;
    period?: number;
    note?: string;
  }[],
  expectedUserId?: number,
): Promise<UserTotpListOut> {
  return jsonFetch<UserTotpListOut>("/api/v1/user/2fa/sync", {
    method: "POST",
    headers: expectedUserHeaders(expectedUserId),
    body: JSON.stringify({ entries }),
  });
}

export async function updateUserTotpEntry(
  entryId: number,
  changes: {
    name?: string;
    issuer?: string;
    secret?: string;
    digits?: 6 | 8;
    period?: number;
    note?: string;
  },
  expectedUserId?: number,
): Promise<UserTotpEntry> {
  return jsonFetch<UserTotpEntry>(`/api/v1/user/2fa/${entryId}`, {
    method: "PATCH",
    headers: expectedUserHeaders(expectedUserId),
    body: JSON.stringify(changes),
  });
}

export async function deleteUserTotpEntry(
  entryId: number,
  expectedUserId?: number,
): Promise<{ success: boolean }> {
  return jsonFetch<{ success: boolean }>(`/api/v1/user/2fa/${entryId}`, {
    method: "DELETE",
    headers: expectedUserHeaders(expectedUserId),
  });
}

// ---------------------------------------------------------------------------
// Merchant self-service: My Shops & My Relays
// ---------------------------------------------------------------------------

export async function fetchUserShops(): Promise<UserShopListOut> {
  return jsonFetch<UserShopListOut>("/api/v1/user/shops");
}

export async function updateUserShop(
  intakeId: number,
  changes: { shop_name?: string; description?: string },
): Promise<UserShopItem> {
  return jsonFetch<UserShopItem>(`/api/v1/user/shops/${intakeId}`, {
    method: "PATCH",
    body: JSON.stringify(changes),
  });
}

export async function fetchUserRelays(): Promise<UserRelayListOut> {
  return jsonFetch<UserRelayListOut>("/api/v1/user/relays");
}

export async function updateUserRelay(
  stationId: number,
  changes: UserRelayUpdateInput,
): Promise<UserRelayItem> {
  return jsonFetch<UserRelayItem>(`/api/v1/user/relays/${stationId}`, {
    method: "PATCH",
    body: JSON.stringify(changes),
  });
}

