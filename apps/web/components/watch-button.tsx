"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Bell, BellRinging, Check } from "@phosphor-icons/react";
import { canonicalProductSlug } from "@/lib/catalog";
import {
  AUTH_CHANGE_EVENT,
  deleteUserSubscription,
  fetchAuthMe,
  fetchUserSubscriptions,
  saveUserSubscription,
  updateUserSubscription,
  type UserSubscriptionItem,
} from "@/lib/auth-client";

export const WATCHLIST_KEY = "ai-price-radar:watchlist:v1";
// Anonymous (not-yet-logged-in) items live under their own key so they are
// never confused with a logged-in account's cloud cache.
export const ANONYMOUS_WATCHLIST_KEY = "ai-price-radar:watchlist:anon:v1";
export const WATCHLIST_EVENT = "ai-price-radar:watchlist-change";
export const MAX_WATCHLIST_ITEMS = 20;

export function userWatchlistKey(userId: number | string): string {
  return `${WATCHLIST_KEY}:user:${userId}`;
}

export type WatchItem = {
  slug: string;
  name: string;
  currency?: string;
  threshold: string;
  added_at: string;
};

export function normalizeWatchThreshold(value: string): string | null {
  const normalized = value.trim();
  if (!normalized) return "";
  if (!/^(?:0|[1-9]\d*)(?:\.\d{0,2})?$/.test(normalized)) return null;
  const amount = Number(normalized);
  return Number.isFinite(amount) && amount > 0 && amount <= 99_999_999.99 ? normalized : null;
}

function normalizeWatchItem(value: unknown): WatchItem | null {
  if (!value || typeof value !== "object") return null;
  const item = value as Partial<WatchItem>;
  if (typeof item.slug !== "string" || !item.slug.trim() || typeof item.name !== "string" || !item.name.trim()) return null;
  if (typeof item.added_at !== "string" || !item.added_at.trim()) return null;
  const threshold = normalizeWatchThreshold(typeof item.threshold === "string" ? item.threshold : "");
  if (threshold === null) return null;
  return {
    slug: canonicalProductSlug(item.slug),
    name: item.name,
    currency: typeof item.currency === "string" && item.currency.trim() ? item.currency : "CNY",
    threshold,
    added_at: item.added_at,
  };
}

function normalizeWatchItems(values: unknown[]): WatchItem[] {
  const items = new Map<string, WatchItem>();
  const canonicalSlugs = new Set<string>();
  for (const value of values) {
    const item = normalizeWatchItem(value);
    if (!item) continue;
    const isCanonical = (value as WatchItem).slug === item.slug;
    if (!items.has(item.slug) || (isCanonical && !canonicalSlugs.has(item.slug))) items.set(item.slug, item);
    if (isCanonical) canonicalSlugs.add(item.slug);
  }
  return [...items.values()];
}

function parseWatchlist(raw: string | null): WatchItem[] {
  if (!raw) return [];
  try {
    const value = JSON.parse(raw);
    return Array.isArray(value) ? normalizeWatchItems(value) : [];
  } catch {
    return [];
  }
}

/** Cloud settings win when a local legacy slug names an existing subscription. */
export function watchItemsToMigrate(local: WatchItem[], cloud: Pick<UserSubscriptionItem, "product_slug">[]): WatchItem[] {
  const existing = new Set(cloud.map((item) => canonicalProductSlug(item.product_slug)));
  return normalizeWatchItems(local).filter((item) => !existing.has(item.slug));
}

/**
 * Persists a list. `cap` is only applied to the anonymous local list, which is
 * the user-facing "max N followed products" rule; the per-account mirror simply
 * reflects the server list (the API imposes no subscription limit).
 */
function persistWatchlist(key: string, items: WatchItem[], cap: number | null): boolean {
  if (typeof window === "undefined") return false;
  let normalized = normalizeWatchItems(items);
  if (cap !== null) {
    normalized = normalized.slice(0, cap);
  }
  try {
    window.localStorage.setItem(key, JSON.stringify(normalized));
    window.dispatchEvent(new Event(WATCHLIST_EVENT));
    return true;
  } catch {
    return false;
  }
}

/** Anonymous (pre-login) list. Used as the one-time migration source. */
export function readAnonymousWatchlist(): WatchItem[] {
  if (typeof window === "undefined") return [];
  let items = parseWatchlist(window.localStorage.getItem(ANONYMOUS_WATCHLIST_KEY));
  if (items.length === 0) {
    // One-time absorb of the legacy shared key, then drop it so it can never
    // leak across accounts (it used to hold another user's cloud cache).
    const legacy = parseWatchlist(window.localStorage.getItem(WATCHLIST_KEY));
    if (legacy.length > 0) {
      items = legacy;
      try {
        window.localStorage.setItem(
          ANONYMOUS_WATCHLIST_KEY,
          JSON.stringify(legacy.slice(0, MAX_WATCHLIST_ITEMS))
        );
        window.localStorage.removeItem(WATCHLIST_KEY);
      } catch {
        // ignore
      }
    }
  }
  return items.slice(0, MAX_WATCHLIST_ITEMS);
}

export function writeAnonymousWatchlist(items: WatchItem[]): boolean {
  return persistWatchlist(ANONYMOUS_WATCHLIST_KEY, items, MAX_WATCHLIST_ITEMS);
}

/** Per-account cloud cache, keyed by user id so accounts cannot leak into each other. */
export function readUserWatchlist(userId: number | string): WatchItem[] {
  if (typeof window === "undefined") return [];
  return parseWatchlist(window.localStorage.getItem(userWatchlistKey(userId)));
}

export function writeUserWatchlist(userId: number | string, items: WatchItem[]): boolean {
  // No cap: this mirrors the server list, which has no limit.
  return persistWatchlist(userWatchlistKey(userId), items, null);
}

export function clearUserWatchlist(userId: number | string): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.removeItem(userWatchlistKey(userId));
    window.dispatchEvent(new Event(WATCHLIST_EVENT));
  } catch {
    // ignore
  }
}

/** Legacy accessors kept for callers that only deal with anonymous data. */
export function readWatchlist(): WatchItem[] {
  return readAnonymousWatchlist();
}

export function writeWatchlist(items: WatchItem[]): boolean {
  return writeAnonymousWatchlist(items);
}

function subscriptionToWatchItem(sub: UserSubscriptionItem): WatchItem {
  return {
    slug: sub.product_slug,
    name: sub.product_name,
    currency: sub.current_currency || "CNY",
    threshold: sub.target_price || "",
    added_at: sub.created_at,
  };
}

let pendingMigration: Promise<number> | null = null;

/**
 * Migrate any locally saved anonymous watchlist items to the authenticated
 * account. Safe to call from any page after login; concurrent callers share
 * one flight and failed items stay in localStorage for later retry.
 */
export function migrateAnonymousWatchlistToCloud(): Promise<number> {
  if (typeof window === "undefined") return Promise.resolve(0);
  if (pendingMigration) return pendingMigration;
  pendingMigration = (async () => {
    const local = readAnonymousWatchlist();
    if (!local.length) return 0;
    try {
      const cloud = await fetchUserSubscriptions();
      const toMigrate = watchItemsToMigrate(local, cloud.items);
      if (!toMigrate.length) {
        writeAnonymousWatchlist([]);
        return 0;
      }
      const results: boolean[] = [];
      for (const item of toMigrate) {
        try {
          await saveUserSubscription({
            product_slug: item.slug,
            target_price: item.threshold || null,
            notify_email: true,
            notify_bot: true,
          });
          results.push(true);
        } catch {
          results.push(false);
        }
      }
      const remaining = toMigrate.filter((_, index) => !results[index]);
      writeAnonymousWatchlist(remaining);
      return results.filter(Boolean).length;
    } catch {
      return 0;
    } finally {
      pendingMigration = null;
    }
  })();
  return pendingMigration;
}

export function WatchButton({
  slug: inputSlug,
  name,
  currency = "CNY",
  suggestedPrice = "",
  compact = false,
}: {
  slug: string;
  name: string;
  currency?: string;
  suggestedPrice?: string | null;
  compact?: boolean;
}) {
  const slug = canonicalProductSlug(inputSlug);
  const [watched, setWatched] = useState(false);
  const [loading, setLoading] = useState(false);
  const [savingTarget, setSavingTarget] = useState(false);
  const [targetSaved, setTargetSaved] = useState(false);
  const [showTargetBar, setShowTargetBar] = useState(false);
  const [targetDraft, setTargetDraft] = useState(
    () => normalizeWatchThreshold(suggestedPrice || "") ?? ""
  );
  const [error, setError] = useState<string | null>(null);
  const [userId, setUserId] = useState<number | null>(null);
  const [cloudSlugs, setCloudSlugs] = useState<Set<string> | null>(null);
  const [authStatus, setAuthStatus] = useState<"loading" | "authenticated" | "anonymous">("loading");

  useEffect(() => {
    let cancelled = false;
    const loadState = async () => {
      setAuthStatus("loading");
      try {
        const auth = await fetchAuthMe();
        if (cancelled) return;
        if (auth.authenticated && auth.user) {
          await migrateAnonymousWatchlistToCloud();
          const cloud = await fetchUserSubscriptions();
          if (cancelled) return;
          const slugs = new Set(cloud.items.map((item) => canonicalProductSlug(item.product_slug)));
          const match = cloud.items.find((item) => canonicalProductSlug(item.product_slug) === slug);
          setUserId(auth.user.id);
          setCloudSlugs(slugs);
          setWatched(slugs.has(slug));
          if (match?.target_price) setTargetDraft(match.target_price);
          setAuthStatus("authenticated");
          writeUserWatchlist(auth.user.id, cloud.items.map(subscriptionToWatchItem));
        } else {
          setUserId(null);
          setCloudSlugs(null);
          const anon = readAnonymousWatchlist();
          const match = anon.find((item) => item.slug === slug);
          setWatched(Boolean(match));
          if (match?.threshold) setTargetDraft(match.threshold);
          setAuthStatus("anonymous");
        }
      } catch {
        if (!cancelled) {
          const anon = readAnonymousWatchlist();
          const match = anon.find((item) => item.slug === slug);
          setUserId(null);
          setCloudSlugs(null);
          setWatched(Boolean(match));
          if (match?.threshold) setTargetDraft(match.threshold);
          setAuthStatus("anonymous");
        }
      }
    };

    void loadState();
    const handleAuthChange = () => void loadState();
    window.addEventListener(AUTH_CHANGE_EVENT, handleAuthChange);
    return () => {
      cancelled = true;
      window.removeEventListener(AUTH_CHANGE_EVENT, handleAuthChange);
    };
  }, [slug]);

  useEffect(() => {
    const syncAnonymousState = () => {
      if (authStatus === "anonymous") {
        const match = readAnonymousWatchlist().find((item) => item.slug === slug);
        setWatched(Boolean(match));
        if (match) setTargetDraft(match.threshold);
      }
    };
    window.addEventListener(WATCHLIST_EVENT, syncAnonymousState);
    window.addEventListener("storage", syncAnonymousState);
    return () => {
      window.removeEventListener(WATCHLIST_EVENT, syncAnonymousState);
      window.removeEventListener("storage", syncAnonymousState);
    };
  }, [authStatus, slug]);

  async function refreshCloudState(accountId: number): Promise<Set<string>> {
    const cloud = await fetchUserSubscriptions();
    const slugs = new Set(cloud.items.map((item) => canonicalProductSlug(item.product_slug)));
    setUserId(accountId);
    setCloudSlugs(slugs);
    setWatched(slugs.has(slug));
    setAuthStatus("authenticated");
    writeUserWatchlist(accountId, cloud.items.map(subscriptionToWatchItem));
    return slugs;
  }

  async function performAddSubscription(accountId: number) {
    setError(null);
    const threshold = normalizeWatchThreshold(targetDraft || suggestedPrice || "") ?? "";
    try {
      const saved = await saveUserSubscription({
        product_slug: slug,
        target_price: threshold || null,
        notify_email: true,
        notify_bot: true,
      });
      writeUserWatchlist(accountId, [
        ...readUserWatchlist(accountId).filter((item) => item.slug !== slug),
        subscriptionToWatchItem(saved),
      ]);
      setUserId(accountId);
      setAuthStatus("authenticated");
      setCloudSlugs((prev) => new Set([...(prev || []), slug]));
      setWatched(true);
      setTargetDraft(saved.target_price || threshold);
      setShowTargetBar(true);
    } catch (err: any) {
      setError(err?.message || "关注失败，请稍后重试");
    }
  }

  async function toggle() {
    if (loading) return;
    setLoading(true);
    setError(null);
    setTargetSaved(false);

    try {
      let auth: { authenticated: boolean; user?: { id: number } | null } = { authenticated: false, user: null };
      try {
        auth = await fetchAuthMe();
      } catch {
        auth = { authenticated: false, user: null };
      }
      if (!auth.authenticated || !auth.user) {
        setUserId(null);
        setCloudSlugs(null);
        setAuthStatus("anonymous");
        const current = readAnonymousWatchlist();
        const isWatched = current.some((item) => item.slug === slug);
        const threshold = normalizeWatchThreshold(targetDraft || suggestedPrice || "") ?? "";
        const next = isWatched
          ? current.filter((item) => item.slug !== slug)
          : [
              ...current,
              {
                slug,
                name,
                currency,
                threshold,
                added_at: new Date().toISOString(),
              },
            ];
        if (!isWatched && current.length >= MAX_WATCHLIST_ITEMS) {
          setError(`匿名关注最多保存 ${MAX_WATCHLIST_ITEMS} 项，请先移除一项或登录同步`);
          return;
        }
        if (!writeAnonymousWatchlist(next)) {
          setError("浏览器未允许保存本地关注清单");
          return;
        }
        setWatched(!isWatched);
        if (!isWatched) {
          setTargetDraft(threshold);
          setShowTargetBar(true);
        } else {
          setShowTargetBar(false);
        }
        return;
      }

      const accountId = auth.user.id;
      const currentCloudSlugs = userId === accountId && cloudSlugs
        ? cloudSlugs
        : await refreshCloudState(accountId);
      const isWatched = currentCloudSlugs.has(slug);
      if (isWatched) {
        try {
          await deleteUserSubscription(slug);
        } catch (err: any) {
          setError(err?.message || "取消关注失败，请稍后重试");
          return;
        }
        writeUserWatchlist(
          accountId,
          readUserWatchlist(accountId).filter((item) => item.slug !== slug)
        );
        setCloudSlugs((prev) => {
          const next = new Set(prev || []);
          next.delete(slug);
          return next;
        });
        setWatched(false);
        setShowTargetBar(false);
      } else {
        await performAddSubscription(accountId);
      }
    } catch (err: any) {
      setError(err?.message || "关注状态暂时无法更新，请稍后重试");
    } finally {
      setLoading(false);
    }
  }

  async function saveTargetPrice() {
    const normalized = normalizeWatchThreshold(targetDraft);
    if (normalized === null) {
      setError("目标价请填写大于 0 的数字（最多两位小数），或留空");
      return;
    }
    setSavingTarget(true);
    setError(null);
    setTargetSaved(false);
    try {
      if (authStatus === "authenticated" && userId !== null) {
        const updated = await updateUserSubscription(slug, { target_price: normalized || null });
        writeUserWatchlist(userId, [
          ...readUserWatchlist(userId).filter((item) => item.slug !== slug),
          subscriptionToWatchItem(updated),
        ]);
      } else {
        const current = readAnonymousWatchlist();
        const next = current.map((item) =>
          item.slug === slug ? { ...item, threshold: normalized } : item
        );
        if (!writeAnonymousWatchlist(next)) {
          setError("浏览器未允许保存本地关注清单");
          return;
        }
      }
      setTargetDraft(normalized);
      setTargetSaved(true);
    } catch (err: any) {
      setError(err?.message || "目标价保存失败，请稍后重试");
    } finally {
      setSavingTarget(false);
    }
  }

  return (
    <div className={compact ? "watch-action-wrap watch-action-compact" : "watch-action-wrap"}>
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={toggle}
          disabled={loading}
          aria-pressed={watched}
          className={`tactile inline-flex items-center gap-1.5 font-medium transition ${
            compact
              ? "min-h-8 rounded-full px-3 text-xs"
              : "rounded-[10px] px-4 py-2.5 text-sm"
          } ${
            watched
              ? "bg-[color:var(--ink)] text-[color:var(--paper)]"
              : "border border-[color:var(--line-strong)] bg-[color:var(--panel)] text-[color:var(--ink)] hover:border-[color:var(--ink)]"
          }`}
        >
          {watched ? <BellRinging size={compact ? 14 : 17} weight="fill" aria-hidden="true" /> : <Bell size={compact ? 14 : 17} aria-hidden="true" />}
          <span>{watched ? "已设降价提醒" : "降价提醒"}</span>
        </button>
        {watched && !showTargetBar ? (
          <button
            type="button"
            onClick={() => setShowTargetBar(true)}
            className="text-xs text-[color:var(--muted)] underline underline-offset-4 hover:text-[color:var(--ink)]"
          >
            {targetDraft ? `目标价 ≤ ¥${targetDraft}` : "设置目标价"}
          </button>
        ) : null}
      </div>
      {watched && showTargetBar ? (
        <div className="watch-target-bar mt-2 flex flex-wrap items-center gap-2 rounded-[8px] border border-[color:var(--line-strong)] bg-[color:var(--panel)] px-3 py-2 text-xs">
          <label className="inline-flex items-center gap-1.5 text-[color:var(--muted)]">
            <span>低于</span>
            <span className="inline-flex items-center rounded border border-[color:var(--line-strong)] bg-[color:var(--paper)] px-1.5 py-0.5 text-[color:var(--ink)]">
              <span className="text-[color:var(--muted)]">{currency === "USD" ? "$" : "¥"}</span>
              <input
                type="number"
                min="0.01"
                step="0.01"
                inputMode="decimal"
                value={targetDraft}
                onChange={(e) => {
                  setTargetDraft(e.target.value);
                  setTargetSaved(false);
                }}
                placeholder="不限"
                aria-label={`${name} 目标提醒价`}
                className="w-16 bg-transparent pl-0.5 text-xs tabular-nums outline-none"
              />
            </span>
            <span>提醒</span>
          </label>
          <button
            type="button"
            onClick={() => void saveTargetPrice()}
            disabled={savingTarget}
            className="rounded border border-[color:var(--line-strong)] px-2 py-0.5 font-medium text-[color:var(--ink)] hover:border-[color:var(--ink)]"
          >
            {targetSaved ? <span className="inline-flex items-center gap-1"><Check size={11} weight="bold" aria-hidden="true" />已保存</span> : savingTarget ? "保存中…" : "保存"}
          </button>
          <span className="text-[color:var(--muted)]">
            {authStatus === "authenticated" ? "已同步云端" : "已暂存本浏览器"} ·{" "}
            <Link prefetch={false} href="/watchlist" className="font-medium text-[color:var(--ink)] underline underline-offset-4">
              {authStatus === "authenticated" ? "管理关注清单" : "管理 / 绑定 QQ 推送"}
            </Link>
          </span>
        </div>
      ) : null}
      {error && (
        <p className="mt-1.5 text-xs text-[color:var(--danger)]" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
