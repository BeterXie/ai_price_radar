"use client";

import React, { useEffect, useState } from "react";
import { usePathname } from "next/navigation";
import Link from "next/link";
import {
  ArrowSquareOut,
  CheckCircle,
  Gift,
  Sparkle,
  WarningCircle,
  X,
} from "@phosphor-icons/react";
import {
  AUTH_CHANGE_EVENT,
  fetchAuthMe,
  claimLuckyDrop,
  fetchCouponDropStatus,
  recordCouponDropTrigger,
} from "@/lib/auth-client";
import type { CouponDropStatus, ShopCoupon } from "@/lib/types";
import { LoginModal } from "@/components/login-modal";
import { safeExternalHttpsUrl } from "@/lib/safe-url";
import {
  hasActiveGlobalOverlay,
  releaseGlobalOverlay,
  tryAcquireGlobalOverlay,
} from "@/lib/global-overlay";
import { LiquidGlassLayers } from "@/components/motion/liquid-glass";
import { CopyWashButton } from "@/components/motion/copy-wash-button";

const STORAGE_KEY_DISMISSED = "apr:coupon_drop_dismissed_v1";
const STORAGE_KEY_LAST_EVAL = "apr:coupon_drop_last_eval_time_v1";
const STORAGE_KEY_EVAL_COUNT = "apr:coupon_drop_eval_count_v1";
const STORAGE_KEY_CLAIMED_SESSION = "apr:coupon_drop_claimed_session_v1";
const COOLDOWN_MS = 12 * 60 * 60 * 1000; // 12 hours after manual dismiss
const EVAL_COOLDOWN_MS = 90 * 1000; // Minimum 90s between probability draws
const STATUS_CACHE_TTL_MS = 60 * 1000; // Reuse drop-status across navigations for 60s
const REQUIRED_ACTIVE_SECONDS = 12; // Cumulative visible active browsing across non-home pages
const MAX_EVALS_PER_SESSION = 4;
const OVERLAY_OWNER = "coupon-drop";

function isDropSilentPath(pathname: string): boolean {
  return (
    pathname === "/" ||
    pathname === "" ||
    pathname.startsWith("/admin") ||
    pathname.startsWith("/account")
  );
}

function isPageReadyForOverlay(): boolean {
  if (typeof document === "undefined") return false;
  if (document.visibilityState !== "visible") return false;
  if (document.querySelector('dialog[open], [aria-modal="true"]')) return false;
  return !hasActiveGlobalOverlay(OVERLAY_OWNER);
}

export function LuckyCouponDrop() {
  const pathname = usePathname();
  const [visible, setVisible] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [claiming, setClaiming] = useState(false);
  const [claimToken, setClaimToken] = useState("");
  const [dropPreview, setDropPreview] = useState<CouponDropStatus | null>(null);
  const [claimedCoupon, setClaimedCoupon] = useState<ShopCoupon | null>(null);
  const [claimMessage, setClaimMessage] = useState<string | null>(null);
  const [isSuccess, setIsSuccess] = useState<boolean | null>(null);
  const [showLoginModal, setShowLoginModal] = useState(false);

  const dialogRef = React.useRef<HTMLDivElement | null>(null);
  const pathnameRef = React.useRef(pathname);
  const activeSecondsRef = React.useRef(0);
  const interactionCountRef = React.useRef(0);
  const lastEvalInteractionRef = React.useRef(0);
  const lastScrollMarkRef = React.useRef(0);
  const evaluatingRef = React.useRef(false);
  const statusCacheRef = React.useRef<{ value: CouponDropStatus; fetchedAt: number } | null>(null);

  useEffect(() => {
    pathnameRef.current = pathname;
  }, [pathname]);

  const invalidateStatusCache = React.useCallback(() => {
    statusCacheRef.current = null;
  }, []);

  const resetRoundState = React.useCallback(() => {
    setVisible(false);
    setModalOpen(false);
    setClaiming(false);
    setClaimToken("");
    setDropPreview(null);
    setClaimedCoupon(null);
    setClaimMessage(null);
    setIsSuccess(null);
    setShowLoginModal(false);
    releaseGlobalOverlay(OVERLAY_OWNER);
  }, []);

  // Invalidate cached drop status whenever login/logout occurs so newly eligible
  // logged-in users don't wait for a stale anonymous status response.
  useEffect(() => {
    const handleAuthChange = () => {
      invalidateStatusCache();
    };
    window.addEventListener(AUTH_CHANGE_EVENT, handleAuthChange);
    return () => {
      window.removeEventListener(AUTH_CHANGE_EVENT, handleAuthChange);
    };
  }, [invalidateStatusCache]);

  // Tear down any visible overlay when navigating onto silent paths (homepage, admin, account).
  useEffect(() => {
    if (isDropSilentPath(pathname)) {
      resetRoundState();
    }
  }, [pathname, resetRoundState]);

  // Cross-page cumulative active browsing + trusted interaction tracker.
  useEffect(() => {
    if (typeof window === "undefined") return;
    let cancelled = false;

    const recordInteraction = (e: Event) => {
      if (!e.isTrusted) return;
      if (isDropSilentPath(pathnameRef.current)) return;
      if (document.visibilityState !== "visible") return;
      interactionCountRef.current += 1;
    };

    const recordScroll = (e: Event) => {
      if (!e.isTrusted) return;
      if (isDropSilentPath(pathnameRef.current)) return;
      if (document.visibilityState !== "visible") return;
      const now = Date.now();
      if (now - lastScrollMarkRef.current < 2000) return;
      lastScrollMarkRef.current = now;
      interactionCountRef.current += 1;
    };

    window.addEventListener("click", recordInteraction, { capture: true, passive: true });
    window.addEventListener("keydown", recordInteraction, { capture: true, passive: true });
    window.addEventListener("scroll", recordScroll, { capture: true, passive: true });

    async function getCachedDropStatus(): Promise<CouponDropStatus | null> {
      const cached = statusCacheRef.current;
      if (cached && Date.now() - cached.fetchedAt < STATUS_CACHE_TTL_MS) {
        return cached.value;
      }
      const fresh = await fetchCouponDropStatus().catch(() => null);
      if (fresh) {
        statusCacheRef.current = { value: fresh, fetchedAt: Date.now() };
      }
      return fresh;
    }

    async function evaluateDrop() {
      if (cancelled || evaluatingRef.current) return;
      const currentPath = pathnameRef.current;
      if (isDropSilentPath(currentPath)) return;
      if (!isPageReadyForOverlay()) return;

      try {
        // 1. Respect session-claimed and manual-dismiss cooldowns before any network call.
        if (sessionStorage.getItem(STORAGE_KEY_CLAIMED_SESSION) === "1") return;
        const lastDismissed = localStorage.getItem(STORAGE_KEY_DISMISSED);
        if (lastDismissed) {
          const diff = Date.now() - parseInt(lastDismissed, 10);
          if (Number.isFinite(diff) && diff < COOLDOWN_MS) return;
        }

        const evalCount = parseInt(sessionStorage.getItem(STORAGE_KEY_EVAL_COUNT) || "0", 10) || 0;
        if (evalCount >= MAX_EVALS_PER_SESSION) return;

        const lastEval =
          sessionStorage.getItem(STORAGE_KEY_LAST_EVAL) ||
          localStorage.getItem(STORAGE_KEY_LAST_EVAL);
        if (lastEval) {
          const diff = Date.now() - parseInt(lastEval, 10);
          if (Number.isFinite(diff) && diff < EVAL_COOLDOWN_MS) return;
        }
      } catch {
        // Continue gracefully if storage is restricted.
      }

      evaluatingRef.current = true;
      try {
        // 2. Query cached drop-status first so disabled / out-of-stock / ineligible visitors stay silent.
        const dropStatus = await getCachedDropStatus();
        if (cancelled) return;
        if (
          !dropStatus ||
          !dropStatus.enabled ||
          !dropStatus.has_stock ||
          dropStatus.probability <= 0
        ) {
          activeSecondsRef.current = 0;
          lastEvalInteractionRef.current = interactionCountRef.current;
          return;
        }

        // 3. Re-check UI availability right before consuming a server-side draw.
        if (isDropSilentPath(pathnameRef.current) || !isPageReadyForOverlay()) return;

        // Mark draw timestamp and session attempt count before hitting the draw endpoint.
        const nowStr = Date.now().toString();
        try {
          sessionStorage.setItem(STORAGE_KEY_LAST_EVAL, nowStr);
          localStorage.setItem(STORAGE_KEY_LAST_EVAL, nowStr);
          const nextCount = (parseInt(sessionStorage.getItem(STORAGE_KEY_EVAL_COUNT) || "0", 10) || 0) + 1;
          sessionStorage.setItem(STORAGE_KEY_EVAL_COUNT, String(nextCount));
        } catch {
          // ignore
        }

        const qualification = await recordCouponDropTrigger(pathnameRef.current).catch(() => null);
        activeSecondsRef.current = 0;
        lastEvalInteractionRef.current = interactionCountRef.current;
        if (cancelled || !qualification?.eligible || !qualification.claim_token) {
          return;
        }

        if (isDropSilentPath(pathnameRef.current) || !isPageReadyForOverlay()) return;
        if (!tryAcquireGlobalOverlay(OVERLAY_OWNER)) return;
        setDropPreview(dropStatus);
        setClaimToken(qualification.claim_token);
        setClaimedCoupon(null);
        setClaimMessage(null);
        setIsSuccess(null);
        setVisible(true);
      } finally {
        evaluatingRef.current = false;
      }
    }

    const tick = window.setInterval(() => {
      if (cancelled || visible || modalOpen || showLoginModal || evaluatingRef.current) return;
      if (isDropSilentPath(pathnameRef.current)) return;
      if (!isPageReadyForOverlay()) return;

      activeSecondsRef.current += 1;
      if (
        activeSecondsRef.current >= REQUIRED_ACTIVE_SECONDS &&
        interactionCountRef.current > lastEvalInteractionRef.current
      ) {
        void evaluateDrop();
      }
    }, 1000);

    return () => {
      cancelled = true;
      window.clearInterval(tick);
      window.removeEventListener("click", recordInteraction, true);
      window.removeEventListener("keydown", recordInteraction, true);
      window.removeEventListener("scroll", recordScroll, true);
    };
  }, [visible, modalOpen, showLoginModal]);

  const handleDismiss = React.useCallback(() => {
    try {
      localStorage.setItem(STORAGE_KEY_DISMISSED, Date.now().toString());
    } catch {
      // ignore
    }
    resetRoundState();
  }, [resetRoundState]);

  const handleCompleteClaim = React.useCallback(() => {
    try {
      sessionStorage.setItem(STORAGE_KEY_CLAIMED_SESSION, "1");
    } catch {
      // ignore
    }
    invalidateStatusCache();
    resetRoundState();
  }, [invalidateStatusCache, resetRoundState]);

  useEffect(() => {
    return () => {
      releaseGlobalOverlay(OVERLAY_OWNER);
    };
  }, []);

  // Dialog a11y: focus the dialog on open, close on Escape, and keep Tab focus
  // cycling inside the dialog while it is open.
  useEffect(() => {
    if (!modalOpen) return;
    dialogRef.current?.focus();
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        if (claimedCoupon) {
          handleCompleteClaim();
        } else {
          handleDismiss();
        }
        return;
      }
      if (event.key !== "Tab" || !dialogRef.current) return;
      const focusable = dialogRef.current.querySelectorAll<HTMLElement>(
        'button:not([disabled]), [href], input, select, textarea, [tabindex]:not([tabindex="-1"])'
      );
      if (focusable.length === 0) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      const current = document.activeElement;
      if (!(current instanceof Node) || !dialogRef.current.contains(current)) {
        event.preventDefault();
        (event.shiftKey ? last : first).focus();
        return;
      }
      if (event.shiftKey && current === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && current === last) {
        event.preventDefault();
        first.focus();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [modalOpen, claimedCoupon, handleCompleteClaim, handleDismiss]);

  const handleOpenClick = () => {
    setModalOpen(true);
  };

  const handleClaim = async () => {
    setClaiming(true);
    setClaimMessage(null);
    try {
      const auth = await fetchAuthMe();
      if (!auth.authenticated || !auth.user) {
        setModalOpen(false);
        setShowLoginModal(true);
        setClaiming(false);
        return;
      }

      if (!claimToken) {
        setIsSuccess(false);
        setClaimMessage("掉落资格已失效，请重新参与活动");
        return;
      }
      const res = await claimLuckyDrop(claimToken);
      setIsSuccess(res.success);
      setClaimMessage(res.message);
      if (res.coupon) {
        setClaimedCoupon(res.coupon);
        invalidateStatusCache();
        try {
          sessionStorage.setItem(STORAGE_KEY_CLAIMED_SESSION, "1");
        } catch {
          // ignore
        }
      }
    } catch (err: any) {
      setIsSuccess(false);
      setClaimMessage(err.message || "领取失败，请稍后重试");
    } finally {
      setClaiming(false);
    }
  };

  if (!visible) return null;
  const claimedShopUrl = safeExternalHttpsUrl(claimedCoupon?.shop_url);
  const isClaimedAccount = claimedCoupon?.reward_type === "account";
  const canDropAccount = Boolean(dropPreview?.eligible_for_account && dropPreview?.has_account_stock);
  const canDropCoupon = Boolean(dropPreview?.has_coupon_stock);
  const isAccountOnlyPreview = canDropAccount && !canDropCoupon;
  const isMixedPreview = canDropAccount && canDropCoupon;

  let bubbleTag = "店铺立减券掉落中";
  let bubbleText = "发现店铺立减券，点击查看！";
  if (isMixedPreview) {
    bubbleTag = "惊喜福利掉落中";
    bubbleText = "发现随机彩蛋福利，点击查看！";
  } else if (isAccountOnlyPreview) {
    bubbleTag = "隐藏福利掉落中";
    bubbleText = "发现成品号惊喜彩蛋，点击查看！";
  }

  let dialogBadgeText = "合作店铺优惠";
  if (claimedCoupon) {
    dialogBadgeText = isClaimedAccount ? "站内隐藏福利" : "合作店铺优惠";
  } else if (canDropAccount) {
    dialogBadgeText = "站内惊喜彩蛋";
  }

  let dialogTitleText = "领取店铺立减券";
  if (claimedCoupon) {
    dialogTitleText = isClaimedAccount ? "福利已存入个人卡包" : "立减券已存入卡包";
  } else if (canDropAccount) {
    dialogTitleText = "领取站点惊喜彩蛋";
  }

  let dialogSubtitleText = "领取后可在卡包查看适用店铺和抵扣金额。";
  if (claimedCoupon) {
    dialogSubtitleText = isClaimedAccount
      ? "请妥善保存以下账号/福利内容，随时可在个人卡包中再次查看和复制。"
      : "下单前请确认适用店铺、使用门槛和有效期。";
  } else if (isMixedPreview) {
    dialogSubtitleText = "领取后随机获得店铺立减券或限量成品号福利，自动存入个人卡包。";
  } else if (isAccountOnlyPreview) {
    dialogSubtitleText = "领取后将直接获得一份限量成品号福利，并自动保存到个人卡包。";
  }

  let previewCardTitle = "店铺立减券（随机掉落）";
  if (isMixedPreview) {
    previewCardTitle = "站点惊喜彩蛋（券码 / 成品号）";
  } else if (isAccountOnlyPreview) {
    previewCardTitle = "限量成品号彩蛋福利";
  }

  return (
    <>
      {/* Floating Lucky Egg Bubble in Bottom-Right */}
      {!modalOpen && !showLoginModal && (
        <aside
          aria-label="站点惊喜福利彩蛋"
          className="coupon-drop-aside floating-above-tabbar-high fixed bottom-20 right-4 sm:right-6 z-40"
        >
          <div className="relative group">
            {/* Close small cross */}
            <button
              type="button"
              onClick={handleDismiss}
              aria-label="暂时关闭提示"
              className="icon-bloom absolute -top-2 -right-2 w-6 h-6 rounded-full bg-[color:var(--panel)] border border-[color:var(--line)] shadow-xs flex items-center justify-center text-[color:var(--muted)] hover:text-[color:var(--ink)] transition text-xs z-10"
            >
              <X size={11} />
            </button>

            {/* Clickable Floating Pill — Liquid Glass + Bencho Conic Luminous Border Beam */}
            <button
              type="button"
              onClick={handleOpenClick}
              className="lg-chrome conic-beam tactile flex items-center gap-2.5 px-3.5 py-2.5 rounded-2xl border border-amber-500/30 text-left"
            >
              <LiquidGlassLayers variant="compact" cornerRadius={16} displacementScale={22} aberrationIntensity={1.1} />
              <div className="w-8 h-8 rounded-xl bg-gradient-to-tr from-amber-500 to-amber-400 text-white flex items-center justify-center shrink-0 shadow-xs">
                <Gift size={18} weight="fill" />
              </div>
              <div className="pr-1">
                <div className="flex items-center gap-1 text-[11px] font-bold text-amber-700 dark:text-amber-300">
                  <Sparkle size={12} weight="fill" />
                  <span>{bubbleTag}</span>
                </div>
                <p className="text-xs font-semibold text-[color:var(--ink)] leading-snug">
                  {bubbleText}
                </p>
              </div>
            </button>
          </div>
        </aside>
      )}

      {/* Interactive Modal Card */}
      {modalOpen && !showLoginModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 sm:p-6">
          {/* Backdrop */}
          <div
            className="bencho-backdrop fixed inset-0 bg-black/45 backdrop-blur-xs transition-opacity"
            onClick={claimedCoupon ? handleCompleteClaim : handleDismiss}
            aria-hidden="true"
          />

          {/* Dialog Body */}
          <div
            ref={dialogRef}
            tabIndex={-1}
            role="dialog"
            aria-modal="true"
            aria-label="站点惊喜福利"
            className="site-dialog coupon-dialog relative w-full max-w-md max-h-[90vh] overflow-y-auto rounded-2xl border border-[color:var(--line-strong)] bg-[color:var(--panel)] p-6 shadow-2xl z-10 space-y-4 outline-none"
          >
            <LiquidGlassLayers variant="dialog" />
            {/* Header */}
            <div className="flex items-start justify-between gap-3">
              <div className="inline-flex items-center gap-1.5 rounded-full border border-amber-500/30 bg-amber-500/15 px-3 py-1 text-xs font-semibold text-amber-800">
                <Gift size={14} weight="fill" />
                <span>{dialogBadgeText}</span>
              </div>
              <button
                type="button"
                onClick={claimedCoupon ? handleCompleteClaim : handleDismiss}
                aria-label="关闭弹窗"
                className="icon-bloom grid h-9 w-9 place-items-center rounded-full text-[color:var(--muted)] hover:text-[color:var(--ink)]"
              >
                <X size={18} />
              </button>
            </div>

            <div>
              <h3 className="text-xl font-extrabold text-[color:var(--ink)] tracking-tight">
                {dialogTitleText}
              </h3>
              <p className="text-xs text-[color:var(--muted)] mt-1 leading-relaxed">
                {dialogSubtitleText}
              </p>
              {!isClaimedAccount && !isAccountOnlyPreview && (
                <p className="text-xs text-[color:var(--muted)] mt-1.5">
                  优惠券由对应店铺提供，不影响 PriceMemo 的报价排序。
                </p>
              )}
            </div>

            {/* Reward Preview / Claim Result */}
            {claimedCoupon ? (
              <div className="p-4 rounded-xl border border-amber-500/30 bg-gradient-to-br from-amber-500/[0.05] to-amber-500/[0.15] space-y-3">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0 flex-1">
                    {isClaimedAccount ? (
                      <>
                        <span className="inline-flex items-center rounded-full bg-indigo-500/15 border border-indigo-500/25 px-2 py-0.5 text-[10px] font-bold text-indigo-800">
                          成品账号 / 免费福利
                        </span>
                        <p className="text-sm font-bold text-[color:var(--ink)] mt-1.5 break-words">
                          {claimedCoupon.name}
                        </p>
                        {claimedCoupon.shop_name ? (
                          <p className="text-[11px] text-[color:var(--muted)] mt-0.5 break-words">
                            关联来源：{claimedCoupon.shop_name}
                          </p>
                        ) : null}
                      </>
                    ) : (
                      <>
                        <div className="flex items-baseline gap-1 text-amber-700">
                          <span className="text-sm font-bold">¥</span>
                          <span className="text-3xl font-black">{claimedCoupon.discount_amount}</span>
                          <span className="text-xs font-semibold ml-2 px-2 py-0.5 rounded-full bg-amber-500/20 text-amber-900">
                            满 {claimedCoupon.min_spend} 元可用
                          </span>
                        </div>
                        <p className="text-xs font-bold text-[color:var(--ink)] mt-1">{claimedCoupon.name}</p>
                        {claimedCoupon.shop_name && (
                          <p className="text-[11px] text-[color:var(--muted)] mt-0.5">
                            适用店铺：{claimedCoupon.shop_name}
                          </p>
                        )}
                      </>
                    )}
                  </div>
                  <span className="shrink-0 text-[10px] px-2 py-0.5 rounded bg-emerald-500/15 border border-emerald-500/30 text-emerald-800 font-semibold">
                    已保存
                  </span>
                </div>

                {claimedCoupon.usage_note ? (
                  <div className="max-h-32 overflow-y-auto rounded-lg border border-amber-500/20 bg-[color:var(--panel)]/80 px-3 py-2 text-[11px] leading-relaxed text-[color:var(--ink)] whitespace-pre-wrap break-words">
                    {claimedCoupon.usage_note}
                  </div>
                ) : null}

                <div className="pt-2 border-t border-amber-500/20 space-y-2 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[11px] text-[color:var(--muted)]">
                      {isClaimedAccount ? "福利 / 账号内容：" : "券码："}
                    </span>
                    <CopyWashButton
                      text={claimedCoupon.code}
                      label="复制"
                      copiedLabel="已复制"
                      failedLabel="请手动复制"
                      iconSize={14}
                      resetMs={2500}
                      className="button-secondary shrink-0 !min-h-8 !min-w-[78px] !px-2.5 rounded-lg text-[11px]"
                    />
                  </div>
                  <code className="block w-full max-h-40 overflow-y-auto px-2.5 py-2 rounded-lg bg-[color:var(--panel)] border border-[color:var(--line)] font-mono font-bold text-xs leading-relaxed text-[color:var(--ink)] break-all select-all">
                    {claimedCoupon.code}
                  </code>
                </div>

                <div className="text-[10px] text-[color:var(--muted)] flex items-center justify-between gap-2">
                  <span>有效期至：{new Date(claimedCoupon.expires_at).toLocaleDateString()}</span>
                  <Link href="/account" className="text-amber-700 hover:underline shrink-0">
                    查看我的卡包 →
                  </Link>
                </div>
              </div>
            ) : (
              <div className="p-4 rounded-xl border border-amber-500/30 bg-amber-500/10 flex items-center justify-between gap-4">
                <div className="flex items-center gap-3">
                  <div className="w-12 h-12 rounded-xl bg-amber-500 text-white flex items-center justify-center font-bold text-lg shrink-0">
                    <Gift size={22} weight="fill" />
                  </div>
                  <div>
                    <h4 className="text-sm font-bold text-[color:var(--ink)]">
                      {previewCardTitle}
                    </h4>
                    <p className="text-[11px] text-[color:var(--muted)] mt-0.5">
                      {canDropAccount
                        ? "具体奖品以领取结果为准 · 限量先到先得"
                        : "面额与适用店铺以领取结果为准 · 限量领取"}
                    </p>
                  </div>
                </div>
                <div className="text-right shrink-0">
                  <span className="text-[10px] font-semibold text-amber-800 bg-amber-500/20 px-2 py-0.5 rounded-full">
                    每日限 1 次
                  </span>
                </div>
              </div>
            )}

            {/* Message alert if any */}
            {claimMessage && !claimedCoupon && (
              <div
                className={`p-3 rounded-xl text-xs flex items-center gap-2 ${
                  isSuccess
                    ? "bg-emerald-500/10 border border-emerald-500/20 text-emerald-800"
                    : "bg-rose-500/10 border border-rose-500/20 text-rose-800"
                }`}
              >
                {isSuccess ? (
                  <CheckCircle size={16} weight="fill" className="shrink-0" />
                ) : (
                  <WarningCircle size={16} weight="fill" className="shrink-0" />
                )}
                <span>{claimMessage}</span>
              </div>
            )}

            {/* Actions */}
            <div className="flex flex-col gap-2.5 pt-2">
              {!claimedCoupon ? (
                <button
                  type="button"
                  onClick={handleClaim}
                  disabled={claiming}
                  className="button-primary tactile w-full py-3 rounded-xl text-sm font-semibold inline-flex items-center justify-center gap-2"
                >
                  <Sparkle size={16} weight="fill" />
                  <span>{claiming ? "正在领取..." : "领取并存入卡包"}</span>
                </button>
              ) : (
                <div className="flex gap-2.5">
                  {claimedShopUrl ? (
                    <a
                      href={claimedShopUrl}
                      target="_blank"
                      rel="noreferrer"
                      className="button-primary tactile flex-1 min-w-0 py-2.5 px-3 rounded-xl text-xs sm:text-sm font-semibold inline-flex items-center justify-center gap-1.5 text-center"
                    >
                      <span className="truncate">
                        {isClaimedAccount
                          ? `前往 ${claimedCoupon.shop_name || "使用"}`
                          : `去 ${claimedCoupon.shop_name || "合作店铺"} 下单`}
                      </span>
                      <ArrowSquareOut size={15} className="shrink-0" />
                    </a>
                  ) : null}
                  <button
                    type="button"
                    onClick={handleCompleteClaim}
                    className="button-secondary tactile flex-1 px-4 py-2.5 rounded-xl text-xs font-semibold text-[color:var(--muted)]"
                  >
                    完成
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Login modal fallback if user is not logged in */}
      <LoginModal
        isOpen={showLoginModal}
        onClose={() => {
          setShowLoginModal(false);
          if (visible) setModalOpen(true);
        }}
        onSuccess={() => {
          invalidateStatusCache();
          setShowLoginModal(false);
          setModalOpen(true);
          void handleClaim();
        }}
      />
    </>
  );
}
