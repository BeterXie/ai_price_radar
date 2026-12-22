"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowClockwise,
  BellRinging,
  CheckCircle,
  Rss,
  Trash,
  Envelope,
  ChatCircleDots,
  User,
  WarningCircle,
  CaretDown,
} from "@phosphor-icons/react";
import type { CatalogResponse, ProductCard } from "@/lib/types";
import { money, relativeTime } from "@/lib/format";
import {
  ANONYMOUS_WATCHLIST_KEY,
  migrateAnonymousWatchlistToCloudDetailed,
  normalizeWatchThreshold,
  readAnonymousWatchlist,
  removeReminder,
  saveCloudTarget,
  WATCHLIST_EVENT,
  type WatchItem,
  writeAnonymousWatchlist,
  writeUserWatchlist,
} from "@/components/watch-button";
import {
  AUTH_CHANGE_EVENT,
  fetchAuthMe,
  fetchUserSubscriptions,
  updateUserSubscription,
  type UserSubscriptionItem,
} from "@/lib/auth-client";
import { LoginModal } from "@/components/login-modal";
import { CopyWashButton } from "@/components/motion/copy-wash-button";
import { SmoothAccordion } from "@/components/motion/smooth-accordion";

const API = process.env.NEXT_PUBLIC_API_BASE_URL || "";

export function WatchlistClient({ previewState }: { previewState?: "empty" | "loading" | "error" }) {
  const [authenticated, setAuthenticated] = useState<boolean>(false);
  const [userId, setUserId] = useState<number | null>(null);
  const [emailBound, setEmailBound] = useState<boolean>(false);
  const [botBound, setBotBound] = useState<boolean>(false);
  const [subscriptions, setSubscriptions] = useState<UserSubscriptionItem[]>([]);
  const [localItems, setLocalItems] = useState<WatchItem[]>([]);
  const [products, setProducts] = useState<Record<string, ProductCard>>({});
  const [loading, setLoading] = useState(true);
  const [loadFailed, setLoadFailed] = useState(false);
  const [siteOrigin, setSiteOrigin] = useState("");
  const [showLoginModal, setShowLoginModal] = useState(false);
  const removeButtons = useRef(new Map<string, HTMLButtonElement>());
  const browseButton = useRef<HTMLAnchorElement>(null);
  const keepButton = useRef<HTMLButtonElement>(null);
  const [removing, setRemoving] = useState(false);
  const [removeCandidate, setRemoveCandidate] = useState<string | null>(null);
  const [actionNotice, setActionNotice] = useState<{ type: "info" | "warning" | "success"; text: string } | null>(null);

  // Threshold draft inputs to allow smooth typing before persisting
  const [thresholdDrafts, setThresholdDrafts] = useState<Record<string, { value: string; status: "editing" | "saving" | "failed" | "invalid" }>>({});
  // Slugs whose product card request finished without data (non-2xx, network
  // error or empty result) so the row can offer a retry instead of spinning.
  const [productLoadFailed, setProductLoadFailed] = useState<Set<string>>(new Set());
  // Bumped by the retry button to re-run the product fetch effect.
  const [productReloadNonce, setProductReloadNonce] = useState(0);
  const loadGeneration = useRef(0);

  // 1. Initial Load: Check Auth & fetch either Cloud Subscriptions or Local Items
  const loadData = useCallback(async () => {
    const generation = ++loadGeneration.current;
    setActionNotice(null);
    setLoading(true);
    setLoadFailed(false);
    setAuthenticated(false);
    setUserId(null);
    setEmailBound(false);
    setBotBound(false);
    setSubscriptions([]);
    setLocalItems([]);
    setProducts({});
    setThresholdDrafts({});
    setRemoveCandidate(null);
    try {
      const auth = await fetchAuthMe();
      if (generation !== loadGeneration.current) return;
      if (auth.authenticated && auth.user) {
        const migration = await migrateAnonymousWatchlistToCloudDetailed(auth.user.id);
        if (generation !== loadGeneration.current) return;

        const cloudData = await fetchUserSubscriptions(auth.user.id);
        if (generation !== loadGeneration.current) return;

        if (migration.error) {
          setActionNotice({
            type: "warning",
            text: "本地暂存的关注商品暂时无法自动同步，仍保留在当前浏览器中，请稍后刷新重试。",
          });
        } else if (migration.attempted > 0) {
          if (migration.succeeded > 0) {
            setActionNotice({
              type: migration.failed > 0 ? "warning" : "success",
              text:
                migration.failed > 0
                  ? `已同步 ${migration.succeeded} 个关注商品至云端，${migration.failed} 个失败（已保留在本地，可稍后重试）。`
                  : `已自动将您浏览器中暂存的 ${migration.succeeded} 个关注商品同步至云端！`,
            });
          } else {
            setActionNotice({
              type: "warning",
              text: `同步失败，${migration.failed} 个本地关注商品仍保留在浏览器中，请稍后重试。`,
            });
          }
        }

        setAuthenticated(true);
        setUserId(auth.user.id);
        setEmailBound(cloudData.email_bound);
        setBotBound(cloudData.bot_bound);
        setSubscriptions(cloudData.items);
        writeUserWatchlist(
          auth.user.id,
          cloudData.items.map((sub) => ({
            slug: sub.product_slug,
            name: sub.product_name,
            currency: sub.current_currency || "CNY",
            threshold: sub.target_price || "",
            added_at: sub.created_at,
          }))
        );
      } else {
        setLocalItems(readAnonymousWatchlist());
      }
    } catch (error: any) {
      if (generation !== loadGeneration.current) return;
      setLoadFailed(true);
      setActionNotice({
        type: "warning",
        text: error?.message || "关注清单暂时无法读取，现有云端和本地记录均未被修改。",
      });
    } finally {
      if (generation === loadGeneration.current) setLoading(false);
    }
  }, []);

  // Initial load runs once. Storage listeners live in their own effect so the
  // state updates made by loadData cannot retrigger it in a loop.
  useEffect(() => {
    void loadData();
    const handleAuthChange = () => void loadData();
    window.addEventListener(AUTH_CHANGE_EVENT, handleAuthChange);
    return () => window.removeEventListener(AUTH_CHANGE_EVENT, handleAuthChange);
  }, [loadData]);

  useEffect(() => {
    setSiteOrigin(window.location.origin);
  }, []);

  useEffect(() => {
    const handleStorageChange = (event: Event) => {
      if (!authenticated) {
        if (event instanceof StorageEvent) {
          if (event.key !== null && event.key !== ANONYMOUS_WATCHLIST_KEY) return;
          setRemoveCandidate(null);
          const next = readAnonymousWatchlist();
          setThresholdDrafts(prev => {
            const drafts = { ...prev };
            for (const slug of Object.keys(prev)) {
              const before = localItems.find(item => item.slug === slug);
              const after = next.find(item => item.slug === slug);
              if (!after || after.added_at !== before?.added_at || after.threshold !== before.threshold) delete drafts[slug];
            }
            return drafts;
          });
        }
        setLocalItems(readAnonymousWatchlist());
      }
    };
    window.addEventListener(WATCHLIST_EVENT, handleStorageChange);
    window.addEventListener("storage", handleStorageChange);
    return () => {
      window.removeEventListener(WATCHLIST_EVENT, handleStorageChange);
      window.removeEventListener("storage", handleStorageChange);
    };
  }, [authenticated, localItems]);

  useEffect(() => {
    if (removeCandidate) keepButton.current?.focus();
  }, [removeCandidate]);

  function keepReminder(slug: string) {
    setRemoveCandidate(null);
    removeButtons.current.get(slug)?.focus();
  }

  // Unified items list
  const displayItems = useMemo(() => {
    if (authenticated) {
      return subscriptions.map((sub) => ({
        slug: sub.product_slug,
        name: sub.product_name,
        currency: sub.current_currency || "CNY",
        threshold: sub.target_price || "",
        notifyEmail: sub.notify_email,
        notifyBot: sub.notify_bot,
      }));
    }
    return localItems.map((item) => ({
      slug: item.slug,
      name: item.name,
      currency: item.currency || "CNY",
      threshold: item.threshold || "",
      notifyEmail: false,
      notifyBot: false,
    }));
  }, [authenticated, subscriptions, localItems]);

  // Load live product cards for price & inventory details
  useEffect(() => {
    let active = true;
    const slugs = displayItems.map((item) => item.slug);
    async function loadProducts() {
      if (displayItems.length === 0) {
        setProducts({});
        setProductLoadFailed(new Set());
        return;
      }
      setProductLoadFailed(new Set());
      const chunks: string[][] = [];
      for (let index = 0; index < slugs.length; index += 20) {
        chunks.push(slugs.slice(index, index + 20));
      }
      const responses = await Promise.all(
        chunks.map(async (chunk) => {
          try {
            const response = await fetch(
              `${API}/api/v1/products?products=${encodeURIComponent(chunk.join(","))}&sort=quality`,
              { cache: "no-store" }
            );
            if (!response.ok) return [];
            return ((await response.json()) as CatalogResponse).items;
          } catch {
            return [];
          }
        })
      );
      if (active) {
        const results = responses.flat();
        setProducts(
          Object.fromEntries(
            results.map((product) => [product.slug, product])
          )
        );
        // Track which rows ended with no data so they can show a retry state
        // instead of a permanent "loading" spinner.
        const loadedSlugs = new Set(
          results.map((product) => product.slug)
        );
        setProductLoadFailed(new Set(slugs.filter((slug) => !loadedSlugs.has(slug))));
      }
    }
    void loadProducts();
    return () => {
      active = false;
    };
  }, [displayItems.map((i) => i.slug).join(","), productReloadNonce]);

  // Atom feed URL for RSS readers
  const feed = useMemo(() => {
    if (!siteOrigin) return { url: "", count: 0, truncated: false };
    const targets: string[] = [];
    for (const item of displayItems.slice(0, 20)) {
      const next = `${item.slug}${item.threshold ? `:${item.threshold}` : ""}`;
      if ([...targets, next].join(",").length > 1000) break;
      targets.push(next);
    }
    if (!targets.length) return { url: "", count: 0, truncated: false };
    const base = API ? new URL(API, siteOrigin).origin : siteOrigin;
    const url = new URL("/api/v1/watch.atom", base);
    url.searchParams.set("targets", targets.join(","));
    return { url: url.toString(), count: targets.length, truncated: targets.length < displayItems.length };
  }, [displayItems, siteOrigin]);
  const feedUrl = feed.url;

  // Update target price
  const handleThresholdChange = (slug: string, value: string) => {
    setThresholdDrafts(prev => ({ ...prev, [slug]: { value, status: "editing" } }));
  };

  const handleThresholdCommit = async (slug: string, retry = false) => {
    const generation = loadGeneration.current;
    const draft = thresholdDrafts[slug];
    if (!draft || draft.status !== (retry ? "failed" : "editing")) return;
    const normalized = normalizeWatchThreshold(draft.value);
    const saving = { value: draft.value, status: "saving" as const };
    const finish = (warning?: string, failure: "failed" | "invalid" | "discard" = "failed") => {
      if (generation !== loadGeneration.current) return;
      setThresholdDrafts(prev => {
        if (prev[slug] !== saving) return prev;
        const next = { ...prev };
        if (warning && failure !== "discard") next[slug] = { value: draft.value, status: failure };
        else delete next[slug];
        return next;
      });
      if (warning) setActionNotice({ type: "warning", text: warning });
      else setActionNotice({ type: "success", text: "目标价已保存。" });
    };
    setThresholdDrafts(prev => ({ ...prev, [slug]: saving }));
    if (normalized === null) {
      finish("目标价须大于 0，最多保留两位小数。", "invalid");
      return;
    }
    if (authenticated && userId !== null) {
      try {
        const updated = await saveCloudTarget(slug, normalized, userId);
        if (generation !== loadGeneration.current) return;
        setSubscriptions(prev => prev.map(s => s.product_slug === slug ? { ...s, target_price: updated.target_price } : s));
        finish();
      } catch (err) {
        finish(err instanceof Error ? err.message : "更新目标价失败，请重试。");
      }
      return;
    }
    const latest = readAnonymousWatchlist();
    const previous = localItems.find(item => item.slug === slug);
    const current = latest.find(item => item.slug === slug);
    if (!current || !previous || previous.added_at !== current.added_at || previous.threshold !== current.threshold) {
      setLocalItems(latest);
      finish("本机记录已变化，已载入最新目标价。", "discard");
      return;
    }
    const next = latest.map(item => item.slug === slug ? { ...item, threshold: normalized } : item);
    if (!writeAnonymousWatchlist(next)) {
      finish("目标价未保存，请检查浏览器的存储权限。");
      return;
    }
    setLocalItems(next);
    finish();
  };

  // Toggle Email Channel
  const handleToggleEmail = async (slug: string, currentVal: boolean) => {
    if (!authenticated) {
      setShowLoginModal(true);
      return;
    }
    if (!currentVal && !emailBound) {
      setActionNotice({
        type: "warning",
        text: "您尚未绑定接收邮箱。请前往个人中心绑定邮箱后，降价邮件提醒即可自动激活。",
      });
    }
    const generation = loadGeneration.current;
    if (userId === null) return;
    try {
      const updated = await updateUserSubscription(slug, { notify_email: !currentVal }, userId);
      if (generation !== loadGeneration.current) return;
      setSubscriptions(prev => prev.map(s => s.product_slug === slug ? { ...s, notify_email: updated.notify_email } : s));
    } catch (err) {
      if (generation !== loadGeneration.current) return;
      setActionNotice({ type: "warning", text: err instanceof Error ? err.message : "更新提醒渠道失败" });
    }
  };

  // Toggle Bot Channel
  const handleToggleBot = async (slug: string, currentVal: boolean) => {
    if (!authenticated) {
      setShowLoginModal(true);
      return;
    }
    if (!currentVal && !botBound) {
      setActionNotice({
        type: "warning",
        text: "您尚未连接 QQ 机器人。请前往个人中心扫码加好友，即可通过私聊接收降价推送与指令交互。",
      });
    }
    const generation = loadGeneration.current;
    if (userId === null) return;
    try {
      const updated = await updateUserSubscription(slug, { notify_bot: !currentVal }, userId);
      if (generation !== loadGeneration.current) return;
      setSubscriptions(prev => prev.map(s => s.product_slug === slug ? { ...s, notify_bot: updated.notify_bot } : s));
    } catch (err) {
      if (generation !== loadGeneration.current) return;
      setActionNotice({ type: "warning", text: err instanceof Error ? err.message : "更新提醒渠道失败" });
    }
  };

  // Remove item
  const handleRemove = async (slug: string) => {
    if (removing || (authenticated && userId === null)) return;
    const generation = loadGeneration.current;
    const index = displayItems.findIndex(item => item.slug === slug);
    const neighbor = displayItems[index + 1] ?? displayItems[index - 1];
    setRemoving(true);
    try {
      await removeReminder(slug, userId);
      if (generation !== loadGeneration.current) return;
      setThresholdDrafts(prev => {
        const next = { ...prev };
        delete next[slug];
        return next;
      });
      setSubscriptions(prev => prev.filter(sub => sub.product_slug !== slug));
      setLocalItems(readAnonymousWatchlist());
      setRemoveCandidate(null);
      requestAnimationFrame(() => {
        if (generation !== loadGeneration.current) return;
        if (neighbor) removeButtons.current.get(neighbor.slug)?.focus();
        else browseButton.current?.focus();
      });
    } catch (err) {
      if (generation !== loadGeneration.current) return;
      setActionNotice({ type: "warning", text: err instanceof Error ? err.message : "删除关注失败" });
      keepReminder(slug);
    } finally {
      setRemoving(false);
    }
  };

  // Loading Skeleton
  if (previewState === "loading" || loading) {
    return (
      <section className="surface-panel p-6 sm:p-8" role="status" aria-busy="true" data-vds-layer="evidence">
        <h2 className="mt-2 text-2xl font-semibold">正在读取关注清单…</h2>
        <div className="mt-6 grid gap-3" aria-hidden="true">
          <span className="h-16 animate-pulse rounded-[10px] bg-[color:var(--subtle)]" />
          <span className="h-16 animate-pulse rounded-[10px] bg-[color:var(--subtle)]" />
          <span className="h-16 animate-pulse rounded-[10px] bg-[color:var(--subtle)]" />
        </div>
      </section>
    );
  }

  // Error preview
  if (previewState === "error" || loadFailed) {
    return (
      <div className="empty-state" role="alert" data-vds-layer="evidence">
        <ArrowClockwise className="mx-auto" size={34} />
        <h2 className="mt-4 text-2xl font-semibold text-[color:var(--ink)]">关注清单暂时无法读取</h2>
        <p className="mt-3 text-sm leading-6">云端与本地关注记录未受影响。退出错误预览后可以重新读取。</p>
        <button type="button" onClick={() => void loadData()} className="button-primary mt-6">
          重新读取
        </button>
      </div>
    );
  }

  // Empty state
  if (previewState === "empty" || !displayItems.length) {
    return (
      <div className="space-y-6">
        <div className="empty-state" role="status">
          <BellRinging className="mx-auto text-[color:var(--info)]" size={38} />
          <h2 className="mt-4 text-2xl font-semibold text-[color:var(--ink)]">还没有关注的商品</h2>
          <p className="mt-3 text-sm leading-6 max-w-md mx-auto text-[color:var(--muted)]">
            打开商品比价页，点按“降价提醒”即可关注。
          </p>
          <div className="mt-6 flex flex-wrap items-center justify-center gap-3">
            <Link ref={browseButton} href="/products" className="button-primary tactile">
              浏览报价目录
            </Link>
            {!authenticated && (
              <button
                type="button"
                onClick={() => setShowLoginModal(true)}
                className="button-secondary tactile"
              >
                登录账号
              </button>
            )}
          </div>
        </div>

        <LoginModal
          isOpen={showLoginModal}
          onClose={() => setShowLoginModal(false)}
          onSuccess={() => void loadData()}
        />
      </div>
    );
  }

  // Count reaching threshold
  const reachedCount = displayItems.filter((item) => {
    const product = products[item.slug];
    const current = product?.lowest_price ? Number(product.lowest_price) : null;
    const threshold = item.threshold ? Number(item.threshold) : null;
    return Boolean(
      product && product.in_stock_count > 0 && threshold !== null && current !== null && current <= threshold
    );
  }).length;

  return (
    <div className="watchlist-content" data-vds-layer="evidence">
      <section className="watchlist-sync">
        {authenticated ? (
          <>
            <div>
              <h2>推送设置</h2>
              <p>邮件{emailBound ? "已绑定" : "未绑定"} · QQ 机器人{botBound ? "已连接" : "未连接"}</p>
            </div>
            <Link href="/account" className="button-secondary">管理推送</Link>
          </>
        ) : (
          <>
            <div>
              <h2>关注仅保存在本机</h2>
              <p>登录后同步清单，设置邮件或 QQ 提醒。</p>
            </div>
            <button type="button" onClick={() => setShowLoginModal(true)} className="button-primary">
              <User size={16} aria-hidden />登录同步
            </button>
          </>
        )}
      </section>

      {actionNotice && (
        <div role="status" className="watchlist-notice" data-kind={actionNotice.type}>
          {actionNotice.type === "success" && <CheckCircle size={18} weight="fill" />}
          {actionNotice.type === "warning" && <WarningCircle size={18} weight="fill" />}
          <span>{actionNotice.text}</span>
          <button type="button" onClick={() => setActionNotice(null)}>关闭</button>
        </div>
      )}

      <section aria-label="关注清单与提醒概况">
        <div className="watchlist-summary">
          <h2>已关注 <span>{displayItems.length}</span></h2>
          <span>{reachedCount} 项达到目标价</span>
        </div>
        <div className="watchlist-items">
          {displayItems.map(item => {
            const product = products[item.slug];
            const current = product?.lowest_price ? Number(product.lowest_price) : null;
            const threshold = item.threshold ? Number(item.threshold) : null;
            const reached = product && product.in_stock_count > 0 && threshold !== null && current !== null && current <= threshold;
            const currency = product?.price_currency || item.currency;
            return (
              <article key={item.slug} className="watchlist-row">
                <div className="watchlist-product">
                  <div>
                    <h3><Link href={`/products/${encodeURIComponent(item.slug)}`}>{product?.display_name || item.name}</Link></h3>
                    <p>
                      {product ? (
                        <>
                          <span className={product.in_stock_count > 0 ? "watch-available" : ""}>
                            {product.in_stock_count > 0 ? `${product.in_stock_count} 条有货` : "暂无现货"}
                          </span>
                          {" · "}{product.trusted_offer_count} 条有效报价 · {relativeTime(product.last_updated_at)}更新
                        </>
                      ) : productLoadFailed.has(item.slug) ? (
                        <>报价暂不可用 <button type="button" onClick={() => setProductReloadNonce(value => value + 1)}>重试</button></>
                      ) : "正在读取报价…"}
                    </p>
                  </div>
                  <div className="watchlist-current">
                    <strong>{product ? money(product.lowest_price, product.price_currency) : "—"}</strong>
                    <span className={reached ? "watch-available" : ""}>{reached ? "已达目标价" : "当前有货价"}</span>
                  </div>
                </div>
                <div>
                  <label className="watchlist-target">
                    <span><span className="sr-only">{item.name} </span>目标价</span>
                    <span className="watch-price-field">
                      <span aria-hidden>{currency === "USD" ? "$" : currency === "CNY" ? "¥" : currency}</span>
                      <input
                        value={thresholdDrafts[item.slug]?.value ?? item.threshold}
                        readOnly={thresholdDrafts[item.slug]?.status === "saving"}
                        aria-invalid={thresholdDrafts[item.slug]?.status === "invalid"}
                        aria-describedby={thresholdDrafts[item.slug]?.status === "invalid" ? `target-error-${item.slug}` : undefined}
                        onChange={event => handleThresholdChange(item.slug, event.target.value)}
                        onBlur={() => void handleThresholdCommit(item.slug)}
                        onKeyDown={event => {
                          if (event.key === "Enter") event.currentTarget.blur();
                        }}
                        inputMode="decimal"
                        placeholder="任意降价"
                      />
                    </span>
                  </label>
                  {thresholdDrafts[item.slug]?.status === "invalid" && (
                    <p id={`target-error-${item.slug}`} className="text-xs text-[color:var(--danger)]">请输入正数，最多两位小数，或留空。</p>
                  )}
                  {thresholdDrafts[item.slug]?.status === "failed" && (
                    <button type="button" className="text-xs text-[color:var(--danger)] underline min-h-11"
                      onClick={event => {
                        event.currentTarget.parentElement?.querySelector("input")?.focus();
                        void handleThresholdCommit(item.slug, true);
                      }}>
                      未确认保存，点按重试
                    </button>
                  )}
                </div>
                <div className="watchlist-actions">
                  <button type="button" onClick={() => void handleToggleEmail(item.slug, item.notifyEmail)}
                    aria-pressed={item.notifyEmail} title={!authenticated ? "登录后设置邮件提醒" : item.notifyEmail ? "关闭邮件提醒" : "开启邮件提醒"}>
                    <Envelope size={16} weight={item.notifyEmail ? "fill" : "regular"} aria-hidden />邮件
                  </button>
                  <button type="button" onClick={() => void handleToggleBot(item.slug, item.notifyBot)}
                    aria-pressed={item.notifyBot} title={!authenticated ? "登录后设置 QQ 提醒" : item.notifyBot ? "关闭 QQ 提醒" : "开启 QQ 提醒"}>
                    <ChatCircleDots size={16} weight={item.notifyBot ? "fill" : "regular"} aria-hidden />QQ
                  </button>
                  <button type="button" disabled={removing} ref={button => { if (button) removeButtons.current.set(item.slug, button); else removeButtons.current.delete(item.slug); }} onClick={() => setRemoveCandidate(item.slug)} className="watch-remove" aria-expanded={removeCandidate === item.slug} aria-label={`移除${item.name}`}>
                    <Trash size={16} aria-hidden />移除
                  </button>
                </div>
                {removeCandidate === item.slug && (
                  <div className="watch-remove-confirm" onKeyDown={event => { if (event.key === "Escape" && !removing) keepReminder(item.slug); }} role="group" aria-label={`确认移除${item.name}`}>
                    <span>移除关注并取消提醒？</span>
                    <button ref={keepButton} type="button" disabled={removing} onClick={() => keepReminder(item.slug)}>保留</button>
                    <button type="button" disabled={removing} className="watch-remove-commit" onClick={() => void handleRemove(item.slug)}>确认移除</button>
                  </div>
                )}
              </article>
            );
          })}
        </div>
        <p className="watchlist-hint">修改目标价后自动保存。留空表示关注任意降价。</p>
      </section>

      <SmoothAccordion
        className="watchlist-feed"
        summaryClassName="flex w-full min-h-[54px] items-center gap-2.5 text-left text-sm font-medium"
        summary={
          <>
            <Rss size={18} aria-hidden />
            <span>用 Atom / RSS 订阅</span>
            <CaretDown size={16} className="bencho-accordion-chevron ml-auto" aria-hidden />
          </>
        }
      >
        <p>将地址添加到阅读器，跟踪这些商品的价格和库存。
          {feed.truncated && ` 当前订阅仅包含前 ${feed.count} 项。`}</p>
        <div className="flex flex-col gap-3 py-3 pb-4 sm:flex-row sm:items-center">
          <input readOnly value={feedUrl} aria-label="Atom Feed 地址" onFocus={event => event.target.select()} className="field" />
          <CopyWashButton
            text={feedUrl}
            label="复制地址"
            copiedLabel="已复制"
            failedLabel="复制失败"
            iconSize={15}
            onCopyFailed={() => setActionNotice({ type: "warning", text: "浏览器未允许复制，请手动复制订阅地址。" })}
            className="button-secondary min-w-[104px] shrink-0"
          />
        </div>
      </SmoothAccordion>

      {/* Login Modal */}
      <LoginModal
        isOpen={showLoginModal}
        onClose={() => setShowLoginModal(false)}
        onSuccess={() => void loadData()}
      />
    </div>
  );
}
