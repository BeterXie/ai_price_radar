"use client";

import Link from "next/link";
import { useEffect, useId, useRef, useState } from "react";
import { Bell, BellRinging, CaretDown, CaretRight, X } from "@phosphor-icons/react";
import { money } from "@/lib/format";
import { LiquidGlassLayers } from "@/components/motion/liquid-glass";
import { canonicalProductSlug } from "@/lib/catalog";
import {
  AUTH_CHANGE_EVENT,
  deleteUserSubscription,
  fetchAuthMe,
  fetchUserSubscriptions,
  requestTimeout,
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
  pendingThresholdSync?: boolean;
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
    ...(item.pendingThresholdSync === true ? { pendingThresholdSync: true } : {}),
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
  let items: WatchItem[];
  try {
    items = parseWatchlist(window.localStorage.getItem(ANONYMOUS_WATCHLIST_KEY));
  } catch {
    return [];
  }
  if (items.length === 0) {
    // One-time absorb of the legacy shared key, then drop it so it can never
    // leak across accounts (it used to hold another user's cloud cache).
    let legacy: WatchItem[] = [];
    try {
      legacy = parseWatchlist(window.localStorage.getItem(WATCHLIST_KEY));
    } catch {
      return [];
    }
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
  try {
    return parseWatchlist(window.localStorage.getItem(userWatchlistKey(userId)));
  } catch {
    return [];
  }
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

export type WatchlistMigrationResult = {
  attempted: number;
  succeeded: number;
  failed: number;
  error?: boolean;
};

const MIGRATION_LOCK_NAME = "ai-price-radar:watchlist-migration:v1";

const migrations = new Map<number | undefined, Promise<WatchlistMigrationResult>>();
let localQueue = Promise.resolve();

async function withMigrationLock<T>(work: () => Promise<T>): Promise<T> {
  const locks = typeof navigator !== "undefined" ? navigator.locks : undefined;
  if (locks && typeof locks.request === "function") {
    let entered = false;
    try {
      const signal = requestTimeout(30000);
      return await locks.request(MIGRATION_LOCK_NAME, { signal }, () => {
        entered = true;
        return work();
      });
    } catch (err) {
      if (entered || !(err instanceof DOMException && err.name === "SecurityError")) throw err;
    }
  }
  const pending = localQueue.then(work);
  localQueue = pending.then(() => {}, () => {});
  return pending;
}

function clearLocalReminder(slug: string) {
  const local = readAnonymousWatchlist();
  if (!local.some(item => item.slug === slug)) return;
  if (!writeAnonymousWatchlist(local.filter(item => item.slug !== slug))) {
    throw new Error("本机记录未移除，请检查浏览器的存储权限后重试。");
  }
}

export function removeReminder(slug: string, accountId: number | null) {
  return withMigrationLock(async () => {
    // Do not leave a pending migration capable of recreating a deleted alert.
    clearLocalReminder(slug);
    if (accountId === null) return;
    await deleteUserSubscription(slug, accountId);
    writeUserWatchlist(accountId, readUserWatchlist(accountId).filter(item => item.slug !== slug));
  });
}

export function addCloudReminder(slug: string, suggested: string, accountId: number) {
  return withMigrationLock(async () => {
    const local = readAnonymousWatchlist().find(item => item.slug === slug);
    const target = local?.threshold ?? suggested;
    const saved = await saveUserSubscription({
      product_slug: slug, create_only: true, target_price: target || null,
    }, accountId);
    const latest = readAnonymousWatchlist().find(item => item.slug === slug);
    if (latest && local && latest.threshold === target && latest.added_at === local.added_at && !latest.pendingThresholdSync) {
      clearLocalReminder(slug);
    }
    return saved;
  });
}

export function saveCloudTarget(slug: string, price: string, accountId: number) {
  return withMigrationLock(async () => {
    const saved = await updateUserSubscription(slug, { target_price: price || null }, accountId);
    clearLocalReminder(slug);
    return saved;
  });
}

async function runWatchlistMigrationLocked(expectedUserId?: number): Promise<WatchlistMigrationResult> {
  let local: WatchItem[];
  try {
    local = readAnonymousWatchlist();
  } catch {
    return { attempted: 0, succeeded: 0, failed: 0 };
  }
  if (!local.length) return { attempted: 0, succeeded: 0, failed: 0 };

  const cloud = await fetchUserSubscriptions(expectedUserId);
  const cloudSlugs = new Set(cloud.items.map((item) => canonicalProductSlug(item.product_slug)));
  const toMigrate = watchItemsToMigrate(local, cloud.items);
  const syncedThresholdBySlug = new Map<string, string>();
  const needsPatchTracking = new Set<string>();
  const attemptedSlugs = new Set<string>();
  const failedSlugs = new Set<string>();

  for (const item of local) {
    if (!cloudSlugs.has(item.slug)) continue;
    if (item.pendingThresholdSync) {
      attemptedSlugs.add(item.slug);
      needsPatchTracking.add(item.slug);
      try {
        await updateUserSubscription(item.slug, { target_price: item.threshold || null }, expectedUserId);
        syncedThresholdBySlug.set(item.slug, item.threshold);
      } catch {
        failedSlugs.add(item.slug);
        // Retain pendingThresholdSync so a later retry reconciles this edit.
      }
    } else {
      // Pre-existing cloud subscription wins over an untouched anonymous duplicate.
      syncedThresholdBySlug.set(item.slug, item.threshold);
    }
  }

  for (const item of toMigrate) {
    attemptedSlugs.add(item.slug);
    try {
      await saveUserSubscription({
        product_slug: item.slug,
        create_only: true,
        target_price: item.threshold || null,
        notify_email: true,
        notify_bot: true,
      }, expectedUserId);
      needsPatchTracking.add(item.slug);
      syncedThresholdBySlug.set(item.slug, item.threshold);
    } catch {
      failedSlugs.add(item.slug);
      // Leave failed entries in localStorage for later retry.
    }
  }

  if (needsPatchTracking.size > 0) {
    // Only reconcile subscriptions whose initial POST/PATCH succeeded in this flight
    // and whose local threshold changed while that request was in flight.
    const latestBeforeSync = readAnonymousWatchlist();
    for (const item of latestBeforeSync) {
      if (!needsPatchTracking.has(item.slug)) continue;
      const synced = syncedThresholdBySlug.get(item.slug);
      if (synced !== undefined && item.threshold !== synced) {
        try {
          await updateUserSubscription(item.slug, { target_price: item.threshold || null }, expectedUserId);
          syncedThresholdBySlug.set(item.slug, item.threshold);
        } catch {
          failedSlugs.add(item.slug);
          // Mark pendingThresholdSync below so a future retry applies this threshold.
        }
      }
    }
  }

  if (syncedThresholdBySlug.size > 0 || needsPatchTracking.size > 0) {
    const latestLocal = readAnonymousWatchlist();
    const remaining: WatchItem[] = [];
    for (const item of latestLocal) {
      const synced = syncedThresholdBySlug.get(item.slug);
      if (synced !== undefined && synced === item.threshold) {
        continue;
      }
      if (needsPatchTracking.has(item.slug)) {
        failedSlugs.add(item.slug);
        remaining.push({ ...item, pendingThresholdSync: true });
      } else {
        remaining.push(item);
      }
    }
    if (!writeAnonymousWatchlist(remaining)) {
      return { attempted: attemptedSlugs.size, succeeded: 0, failed: attemptedSlugs.size, error: true };
    }
  }
  const attempted = attemptedSlugs.size;
  const failed = failedSlugs.size;
  return { attempted, succeeded: Math.max(0, attempted - failed), failed };
}

/**
 * Migrate any locally saved anonymous watchlist items to the authenticated
 * account and return detailed counts. Serialized within a tab via
 * a per-user promise and across tabs via Web Locks when available.
 */
export function migrateAnonymousWatchlistToCloudDetailed(expectedUserId?: number): Promise<WatchlistMigrationResult> {
  if (typeof window === "undefined") return Promise.resolve({ attempted: 0, succeeded: 0, failed: 0 });
  const pendingMigration = migrations.get(expectedUserId);
  if (pendingMigration) return pendingMigration;

  const flight = (async () => {
    try {
      return await withMigrationLock(() => runWatchlistMigrationLocked(expectedUserId));
    } catch {
      return { attempted: 0, succeeded: 0, failed: 0, error: true };
    } finally {
      migrations.delete(expectedUserId);
    }
  })();
  migrations.set(expectedUserId, flight);
  return flight;
}

/**
 * Migrate any locally saved anonymous watchlist items to the authenticated
 * account. Safe to call from any page after login.
 */
export async function migrateAnonymousWatchlistToCloud(expectedUserId?: number): Promise<number> {
  const result = await migrateAnonymousWatchlistToCloudDetailed(expectedUserId);
  return result.succeeded;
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
  const currencySymbol = currency === "USD" ? "$" : "¥";
  const defaultTarget = normalizeWatchThreshold(suggestedPrice || "") ?? "";
  // An empty target watches all price drops. Null means the product isn't followed.
  const [savedTarget, setSavedTarget] = useState<string | null>(null);
  const [targetDraft, setTargetDraft] = useState("");
  const [pending, setPending] = useState<"add" | "save" | "remove" | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [userId, setUserId] = useState<number | null>(null);
  const [authStatus, setAuthStatus] = useState<"loading" | "authenticated" | "anonymous" | "error">("loading");
  const versionRef = useRef(0);
  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const field = useRef<HTMLInputElement>(null);
  const originalTarget = useRef<string | null>(null);
  const cancelTrigger = useRef<HTMLButtonElement>(null);
  const keepButton = useRef<HTMLButtonElement>(null);
  const restoreFocus = useRef(false);
  const titleId = useId();
  const hintId = useId();
  const watched = savedTarget !== null;
  const local = authStatus === "anonymous";

  useEffect(() => {
    if (!dialog.current?.open) return;
    if (confirmRemove) keepButton.current?.focus();
    else if (restoreFocus.current) cancelTrigger.current?.focus();
    restoreFocus.current = confirmRemove;
  }, [confirmRemove]);

  function closeEditor() {
    restoreFocus.current = false;
    dialog.current?.close();
    setConfirmRemove(false);
    trigger.current?.focus({ preventScroll: true });
  }

  useEffect(() => {
    let cancelled = false;
    const loadState = async () => {
      const version = ++versionRef.current;
      dialog.current?.close();
      setAuthStatus("loading");
      setSavedTarget(null);
      setPending(null);
      setNotice("");
      setError("");
      try {
        const auth = await fetchAuthMe();
        if (cancelled || version !== versionRef.current) return;
        if (auth.authenticated && auth.user) {
          await migrateAnonymousWatchlistToCloud(auth.user.id);
          const cloud = await fetchUserSubscriptions(auth.user.id);
          if (cancelled || version !== versionRef.current) return;
          const match = cloud.items.find(item => canonicalProductSlug(item.product_slug) === slug);
          setUserId(auth.user.id);
          setSavedTarget(match ? match.target_price ?? "" : null);
          setAuthStatus("authenticated");
          writeUserWatchlist(auth.user.id, cloud.items.map(subscriptionToWatchItem));
        } else {
          setUserId(null);
          setSavedTarget(readAnonymousWatchlist().find(item => item.slug === slug)?.threshold ?? null);
          setAuthStatus("anonymous");
        }
      } catch {
        if (!cancelled && version === versionRef.current) {
          setAuthStatus("error");
          setError("暂时无法读取关注状态，请重试。");
        }
      }
    };
    void loadState();
    const handleAuthChange = () => void loadState();
    window.addEventListener(AUTH_CHANGE_EVENT, handleAuthChange);
    return () => {
      cancelled = true;
      versionRef.current += 1;
      window.removeEventListener(AUTH_CHANGE_EVENT, handleAuthChange);
    };
  }, [slug]);

  useEffect(() => {
    if (!local) return;
    const sync = () => {
      const item = readAnonymousWatchlist().find(entry => entry.slug === slug);
      setSavedTarget(item?.threshold ?? null);
      if (!dialog.current?.open) return;
      if (!item) {
        closeEditor();
      } else if (item.threshold !== originalTarget.current) {
        setConfirmRemove(false);
        if (targetDraft === originalTarget.current) {
          originalTarget.current = item.threshold;
          setTargetDraft(item.threshold);
        } else {
          setError("目标价已在其他页面修改，请重新打开核对。");
        }
      }
    };
    window.addEventListener(WATCHLIST_EVENT, sync);
    window.addEventListener("storage", sync);
    return () => {
      window.removeEventListener(WATCHLIST_EVENT, sync);
      window.removeEventListener("storage", sync);
    };
  }, [local, slug, targetDraft]);

  function edit() {
    if (savedTarget === null || pending) return;
    setError("");
    originalTarget.current = savedTarget;
    setTargetDraft(savedTarget);
    setConfirmRemove(false);
    dialog.current?.showModal();
  }

  async function commit(action: "add" | "save" | "remove") {
    if (pending) return;
    const price = action === "save" ? normalizeWatchThreshold(targetDraft) : defaultTarget;
    if (price === null) {
      setError("请输入大于 0 的金额，最多两位小数，或留空。");
      field.current?.focus();
      return;
    }
    const version = ++versionRef.current;
    setPending(action);
    setError("");
    setNotice("");
    try {
      const auth = await fetchAuthMe();
      if (version !== versionRef.current) return;
      const accountId = auth.authenticated && auth.user ? auth.user.id : null;
      if ((action !== "add" || authStatus === "authenticated") && accountId !== userId) {
        setError("登录状态已变化，请刷新页面后重试。");
        return;
      }
      let result: string | null = action === "remove" ? null : price;
      if (accountId === null) {
        const items = readAnonymousWatchlist();
        const existing = items.find(item => item.slug === slug);
        if (action === "add" && existing) {
          // Another tab or the initial page load may have filled this in.
          setSavedTarget(existing.threshold);
          setUserId(null);
          setAuthStatus("anonymous");
          return;
        }
        if (action === "add" && items.length >= MAX_WATCHLIST_ITEMS) {
          setError(`本机最多关注 ${MAX_WATCHLIST_ITEMS} 项，请先移除一项或登录同步。`);
          return;
        }
        if (action !== "add" && !existing) {
          setSavedTarget(null);
          closeEditor();
          return;
        }
        if (action !== "add" && existing?.threshold !== originalTarget.current) {
          setError("目标价已在其他页面修改，请重新打开核对。");
          return;
        }
        if (action === "remove") {
          clearLocalReminder(slug);
        } else {
          const next = action === "save"
            ? items.map(item => item.slug === slug ? { ...item, threshold: price } : item)
            : [...items, { slug, name, currency, threshold: price, added_at: new Date().toISOString() }];
          if (!writeAnonymousWatchlist(next)) {
            setError("无法保存，请允许浏览器使用本地存储。");
            return;
          }
        }
      } else if (action === "remove") {
        await removeReminder(slug, accountId);
      } else {
        const saved = action === "add"
          ? await addCloudReminder(slug, price, accountId)
          : await saveCloudTarget(slug, price, accountId);
        result = saved.target_price ?? "";
        writeUserWatchlist(accountId, [
          ...readUserWatchlist(accountId).filter(item => item.slug !== slug),
          subscriptionToWatchItem(saved),
        ]);
      }
      if (version !== versionRef.current) return;
      setUserId(accountId);
      setAuthStatus(accountId === null ? "anonymous" : "authenticated");
      setSavedTarget(result);
      setNotice(action === "remove" ? "已取消降价提醒" : accountId === null ? "目标价已保存在本机，登录后可接收推送" : "提醒已同步到账号");
      if (action !== "add") closeEditor();
    } catch (err) {
      if (version !== versionRef.current) return;
      if (err instanceof DOMException && err.name === "TimeoutError") {
        setError("请求超时，请刷新页面确认提醒状态。");
      } else {
        setError(err instanceof Error ? err.message : "更新失败，请稍后再试。");
      }
    } finally {
      if (version === versionRef.current) setPending(null);
    }
  }

  const summary = savedTarget ? money(savedTarget, currency) : "任意降价";
  return (
    <div className={compact ? "watch-action-wrap watch-action-compact" : "watch-action-wrap"}>
      <button
        ref={trigger}
        type="button"
        className="watch-trigger"
        data-watched={watched}
        aria-haspopup={watched ? "dialog" : undefined}
        aria-label={watched ? `编辑${name}降价提醒，${local ? "本机" : ""}${savedTarget ? "目标价" : ""}${summary}` : undefined}
        aria-disabled={pending ? true : undefined}
        onClick={watched ? edit : () => void commit("add")}
      >
        {watched ? <BellRinging size={16} weight="fill" aria-hidden /> : <Bell size={16} aria-hidden />}
        {watched ? (
          <>
            {(savedTarget || local) && <span>{local ? "本机" : ""}{savedTarget ? "目标价" : ""}</span>}
            <strong>{summary}</strong>
            <CaretDown size={13} weight="bold" aria-hidden />
          </>
        ) : pending === "add" ? "保存中…" : "降价提醒"}
      </button>
      <span className="sr-only" role="status">{notice}</span>
      {!watched && error && <p className="watch-error" role="alert">{error}</p>}
      {watched && (
        <dialog
          ref={dialog}
          aria-labelledby={titleId}
          className="watch-editor"
          onCancel={event => {
            event.preventDefault();
            if (pending) return;
            if (confirmRemove) setConfirmRemove(false);
            else closeEditor();
          }}
          onClick={event => { if (event.target === event.currentTarget && !pending) closeEditor(); }}
        >
          <LiquidGlassLayers variant="dialog" />
          <form onSubmit={event => { event.preventDefault(); void commit("save"); }}>
            <header>
              <div>
                <h2 id={titleId}>降价提醒</h2>
                <p>{name}{suggestedPrice && ` · 当前有货价 ${money(suggestedPrice, currency)}`}</p>
              </div>
              <button type="button" className="watch-close" disabled={!!pending} onClick={closeEditor} aria-label="关闭降价提醒设置">
                <X size={19} aria-hidden />
              </button>
            </header>
            <label htmlFor={`${titleId}-price`}>目标价</label>
            <div className="watch-price-row">
              <div className="watch-price-field">
                <span>{currencySymbol}</span>
                <input
                  ref={field}
                  id={`${titleId}-price`}
                  inputMode="decimal"
                  enterKeyHint="done"
                  value={targetDraft}
                  onChange={event => { setTargetDraft(event.target.value); setError(""); }}
                  placeholder="不限"
                  aria-describedby={hintId}
                  aria-invalid={!!error}
                  disabled={!!pending}
                />
              </div>
              <button type="submit" disabled={!!pending}>{pending === "save" ? "保存中…" : "保存"}</button>
            </div>
            {error && <p className="watch-error" role="alert">{error}</p>}
            <p id={hintId} className="watch-hint">留空表示关注任意降价。{local ? "仅保存在本机，登录后可接收邮件或 QQ 提醒。" : "已同步到账号，可在关注清单管理邮件和 QQ 提醒。"}</p>
            <div className="watch-controls">
              {confirmRemove ? (
                <div className="watch-remove-confirm" role="group" aria-label="确认取消降价提醒">
                  <span>取消提醒？</span>
                  <button ref={keepButton} type="button" disabled={!!pending} onClick={() => setConfirmRemove(false)}>保留</button>
                  <button type="button" className="watch-remove-commit" disabled={!!pending} onClick={() => void commit("remove")}>
                    {pending === "remove" ? "取消中…" : "确认取消"}
                  </button>
                </div>
              ) : (
                <>
                  {pending ? <span>管理关注与推送</span> : (
                    <Link href="/watchlist" prefetch={false} onClick={closeEditor}>管理关注与推送<CaretRight size={14} aria-hidden /></Link>
                  )}
                  <button ref={cancelTrigger} type="button" disabled={!!pending} onClick={() => setConfirmRemove(true)}>取消提醒</button>
                </>
              )}
            </div>
          </form>
        </dialog>
      )}
    </div>
  );
}
