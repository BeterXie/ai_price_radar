"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { usePathname } from "next/navigation";
import { Coffee, GithubLogo, Heart, UsersThree, X } from "@phosphor-icons/react";
import {
  COMMUNITY_ENABLED,
  COMMUNITY_QQ_GROUP,
  COMMUNITY_QQ_GROUP_URL,
  GITHUB_REPOSITORY_URL,
  SUPPORT_AVAILABLE,
  SUPPORT_METHODS,
} from "@/lib/community";
import type { CommunityNotice } from "@/lib/types";
import { releaseGlobalOverlay, tryAcquireGlobalOverlay } from "@/lib/global-overlay";
import { dismissGlassDialog, LiquidGlassLayers } from "@/components/motion/liquid-glass";

type PromptKind = "community" | "github" | "support";
const OVERLAY_OWNER = "community-prompt";
const PROMPT_BLOCKERS = ".floating-above-tabbar:not(.community-prompt), .report-form[data-in-view], .report-form:focus-within, .report-form[aria-busy=true]";

const DAY = 24 * 60 * 60 * 1000;
const storageKeys = {
  sessionStarted: "apr:community:session-started",
  sessionPromptShown: "apr:community:prompt-shown",
  sessionCount: "apr:community:session-count",
  pageViews: "apr:community:page-views",
  lastPromptAt: "apr:community:last-prompt-at",
  communityUntil: "apr:community:community-until",
  githubUntil: "apr:community:github-until",
  supportUntil: "apr:community:support-until",
};

function storedNumber(storage: Storage, key: string) {
  const value = Number(storage.getItem(key) || "0");
  return Number.isFinite(value) ? value : 0;
}

function excludedPath(pathname: string) {
  return pathname.startsWith("/admin") || pathname.startsWith("/shops/submit");
}

export function CommunityPrompts({ communityNotice }: { communityNotice?: CommunityNotice | null }) {
  const pathname = usePathname();
  const [prompt, setPrompt] = useState<PromptKind | null>(null);
  const [supportOpen, setSupportOpen] = useState(false);
  const [activeMethodId, setActiveMethodId] = useState(SUPPORT_METHODS[0]?.id || "wechat");
  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const modalRootRef = useRef<HTMLDivElement>(null);
  const supportDialog = useRef<HTMLElement>(null);

  const isCommunityEnabled =
    communityNotice !== undefined && communityNotice !== null
      ? communityNotice.enabled
      : COMMUNITY_ENABLED;
  const communityTitle = communityNotice?.title?.trim() || "加入 AI 比价交流群";
  const communityDesc =
    communityNotice?.desc?.trim() ||
    `第一时间获取各大卡网最新特价、库存补货、封号避坑与 API 渠道动态。QQ群号：${
      communityNotice?.qq_group?.trim() || COMMUNITY_QQ_GROUP
    }`;
  const communityGroupUrl = communityNotice?.qq_url?.trim() || COMMUNITY_QQ_GROUP_URL;
  const communityBtnText = communityNotice?.btn_text?.trim() || "一键加入 QQ 群";

  const rememberPrompt = useCallback(() => {
    try {
      sessionStorage.setItem(storageKeys.sessionPromptShown, "1");
      localStorage.setItem(storageKeys.lastPromptAt, String(Date.now()));
    } catch {
      // Storage may be unavailable in strict privacy modes. The UI still works.
    }
  }, []);

  const snooze = useCallback((kind: PromptKind, days: number) => {
    try {
      const key =
        kind === "community"
          ? storageKeys.communityUntil
          : kind === "github"
            ? storageKeys.githubUntil
            : storageKeys.supportUntil;
      localStorage.setItem(key, String(Date.now() + days * DAY));
      localStorage.setItem(storageKeys.lastPromptAt, String(Date.now()));
    } catch {
      // Closing the prompt must never depend on storage access.
    }
  }, []);

  const dismissPrompt = useCallback((kind: PromptKind, days: number) => {
    snooze(kind, days);
    setPrompt(null);
    releaseGlobalOverlay(OVERLAY_OWNER);
  }, [snooze]);

  const openSupport = useCallback(() => {
    if (!SUPPORT_AVAILABLE) return;
    rememberPrompt();
    setPrompt(null);
    if (!tryAcquireGlobalOverlay(OVERLAY_OWNER)) return;
    setSupportOpen(true);
  }, [rememberPrompt]);

  const closeSupport = useCallback(() => {
    dismissGlassDialog(supportDialog.current, () => {
      snooze("support", 30);
      setSupportOpen(false);
      releaseGlobalOverlay(OVERLAY_OWNER);
    });
  }, [snooze]);

  useEffect(() => {
    if (excludedPath(pathname)) {
      setPrompt(null);
      setSupportOpen(false);
      releaseGlobalOverlay(OVERLAY_OWNER);
      return;
    }
    // Disabling the community notice (e.g. an admin toggles it off) must both
    // cancel a queued timer and remove an already-visible community prompt.
    if (!isCommunityEnabled) {
      setPrompt((current) => (current === "community" ? null : current));
    }

    try {
      if (!sessionStorage.getItem(storageKeys.sessionStarted)) {
        sessionStorage.setItem(storageKeys.sessionStarted, "1");
        localStorage.setItem(
          storageKeys.sessionCount,
          String(storedNumber(localStorage, storageKeys.sessionCount) + 1),
        );
      }

      const pageKey = `apr:community:viewed:${pathname}`;
      if (!sessionStorage.getItem(pageKey)) {
        sessionStorage.setItem(pageKey, "1");
        localStorage.setItem(
          storageKeys.pageViews,
          String(storedNumber(localStorage, storageKeys.pageViews) + 1),
        );
      }

      if (sessionStorage.getItem(storageKeys.sessionPromptShown)) return;

      const now = Date.now();
      if (now - storedNumber(localStorage, storageKeys.lastPromptAt) < 7 * DAY) return;

      const sessions = storedNumber(localStorage, storageKeys.sessionCount);
      const pageViews = storedNumber(localStorage, storageKeys.pageViews);

      const communityEligible =
        isCommunityEnabled &&
        (sessions >= 1 || pageViews >= 1) &&
        now >= storedNumber(localStorage, storageKeys.communityUntil);
      const supportEligible =
        SUPPORT_AVAILABLE &&
        sessions >= 3 &&
        now >= storedNumber(localStorage, storageKeys.supportUntil);
      const githubEligible =
        Boolean(GITHUB_REPOSITORY_URL) &&
        (sessions >= 2 || pageViews >= 2) &&
        now >= storedNumber(localStorage, storageKeys.githubUntil);

      const nextPrompt: PromptKind | null = communityEligible
        ? "community"
        : supportEligible
          ? "support"
          : githubEligible
            ? "github"
            : null;
      if (!nextPrompt) return;

      const delayMs = nextPrompt === "community" ? 25_000 : nextPrompt === "support" ? 60_000 : 45_000;
      let retryTimer: number | undefined;
      const showWhenAvailable = () => {
        try {
          const until = { community: storageKeys.communityUntil, support: storageKeys.supportUntil, github: storageKeys.githubUntil };
          if (sessionStorage.getItem(storageKeys.sessionPromptShown)
            || Date.now() - storedNumber(localStorage, storageKeys.lastPromptAt) < 7 * DAY
            || Date.now() < storedNumber(localStorage, until[nextPrompt])) return;
        } catch {
          return;
        }
        if (!document.querySelector(`dialog[open], [aria-modal="true"], ${PROMPT_BLOCKERS}`) && tryAcquireGlobalOverlay(OVERLAY_OWNER)) {
          rememberPrompt();
          setPrompt(nextPrompt);
        } else {
          retryTimer = window.setTimeout(showWhenAvailable, 5_000);
        }
      };
      const timer = window.setTimeout(showWhenAvailable, delayMs);
      return () => {
        window.clearTimeout(timer);
        if (retryTimer !== undefined) window.clearTimeout(retryTimer);
      };
    } catch {
      return;
    }
  }, [pathname, rememberPrompt, isCommunityEnabled]);

  // Release the slot when a higher-priority surface appears after the prompt.
  useEffect(() => {
    if (!prompt || supportOpen) return;
    const dismissIfBlocked = () => {
      if (!document.querySelector(PROMPT_BLOCKERS)) return;
      setPrompt(null);
      releaseGlobalOverlay(OVERLAY_OWNER);
    };
    const observer = new MutationObserver(dismissIfBlocked);
    observer.observe(document.body, {
      childList: true, subtree: true, attributeFilter: ["data-in-view", "aria-busy"],
    });
    document.addEventListener("focusin", dismissIfBlocked);
    dismissIfBlocked();
    return () => {
      observer.disconnect();
      document.removeEventListener("focusin", dismissIfBlocked);
    };
  }, [prompt, supportOpen]);

  useEffect(() => {
    if (!SUPPORT_AVAILABLE) return;
    const openFromHash = () => {
      if (window.location.hash !== "#support-author") return;
      if (!tryAcquireGlobalOverlay(OVERLAY_OWNER)) return;
      rememberPrompt();
      setPrompt(null);
      setSupportOpen(true);
      window.history.replaceState(null, "", `${window.location.pathname}${window.location.search}`);
    };
    openFromHash();
    window.addEventListener("hashchange", openFromHash);
    return () => window.removeEventListener("hashchange", openFromHash);
  }, [rememberPrompt]);

  useEffect(() => () => releaseGlobalOverlay(OVERLAY_OWNER), []);

  useEffect(() => {
    if (!supportOpen) return;
    const previouslyFocused = document.activeElement as HTMLElement | null;
    const originalOverflow = document.body.style.overflow;
    const inertedSiblings = Array.from(document.body.children)
      .filter((element): element is HTMLElement => element instanceof HTMLElement && element !== modalRootRef.current)
      .map((element) => ({ element, wasInert: element.hasAttribute("inert") }));
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        closeSupport();
        return;
      }
      if (event.key !== "Tab") return;
      const dialog = supportDialog.current;
      if (!dialog) return;
      const focusable = Array.from(dialog.querySelectorAll<HTMLElement>(
        'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
      )).filter((element) => element.offsetParent !== null);
      if (focusable.length === 0) {
        event.preventDefault();
        dialog.focus();
        return;
      }
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (!dialog.contains(document.activeElement) || (event.shiftKey && document.activeElement === first)) {
        event.preventDefault();
        (event.shiftKey ? last : first).focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    document.body.style.overflow = "hidden";
    inertedSiblings.forEach(({ element }) => element.setAttribute("inert", ""));
    document.addEventListener("keydown", onKeyDown);
    closeButtonRef.current?.focus();
    return () => {
      document.body.style.overflow = originalOverflow;
      inertedSiblings.forEach(({ element, wasInert }) => {
        if (!wasInert) element.removeAttribute("inert");
      });
      document.removeEventListener("keydown", onKeyDown);
      previouslyFocused?.focus();
    };
  }, [closeSupport, supportOpen]);

  const activeMethod = SUPPORT_METHODS.find((method) => method.id === activeMethodId) || SUPPORT_METHODS[0];

  return (
    <>
      {prompt && (
        <aside
          aria-label={
            prompt === "community"
              ? "交流群提示"
              : prompt === "github"
                ? "开源项目提示"
                : "支持作者提示"
          }
          className="community-prompt lg-chrome floating-above-tabbar-high fixed inset-x-4 bottom-20 z-40 md:right-auto md:bottom-8 md:w-[420px]"
        >
          <LiquidGlassLayers variant="regular" cornerRadius={20} />
          <div className="lg-scroll-body community-prompt-body flex items-start gap-4">
            <div className="community-icon">
              {prompt === "community" ? (
                <UsersThree size={23} weight="bold" />
              ) : prompt === "github" ? (
                <GithubLogo size={23} weight="fill" />
              ) : (
                <Coffee size={23} weight="bold" />
              )}
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex items-start justify-between gap-3">
                <h2 className="text-lg font-semibold tracking-[-.03em]">
                  {prompt === "community"
                    ? communityTitle
                    : prompt === "github"
                      ? "觉得网站有用？"
                      : "这个工具帮到你了吗？"}
                </h2>
                <button
                  type="button"
                  onClick={() => dismissPrompt(prompt, prompt === "community" ? 14 : prompt === "github" ? 14 : 30)}
                  aria-label="关闭提示"
                  className="tactile community-close"
                >
                  <X size={18} />
                </button>
              </div>
              <p className="mt-2 text-sm leading-6 text-[color:var(--muted)]">
                {prompt === "community"
                  ? communityDesc
                  : prompt === "github"
                    ? "AI Price Memory 已在 GitHub 开源。欢迎查看代码、提交建议，顺手点个 Star。"
                    : "开发、服务器和数据维护需要持续投入。你可以自愿请作者喝杯咖啡。"}
              </p>
              <div className="community-actions">
                {prompt === "community" ? (
                  <a
                    href={communityGroupUrl}
                    target="_blank"
                    rel="noreferrer"
                    onClick={() => dismissPrompt("community", 14)}
                    className="button-primary tactile"
                  >
                    {communityBtnText}
                  </a>
                ) : prompt === "github" ? (
                  <a
                    href={GITHUB_REPOSITORY_URL}
                    target="_blank"
                    rel="noreferrer"
                    onClick={() => dismissPrompt("github", 30)}
                    className="button-primary tactile"
                  >
                    去 GitHub 点 Star
                  </a>
                ) : (
                  <button
                    type="button"
                    onClick={openSupport}
                    className="button-primary tactile"
                  >
                    支持作者
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => dismissPrompt(prompt, prompt === "community" ? 14 : prompt === "github" ? 14 : 30)}
                  className="button-secondary tactile"
                >
                  稍后再说
                </button>
              </div>
            </div>
          </div>
        </aside>
      )}

      {supportOpen && activeMethod && (
        <div
          ref={modalRootRef}
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) closeSupport();
          }}
          className="bencho-backdrop fixed inset-0 z-[60] grid place-items-center bg-black/50 p-4 backdrop-blur-[6px]"
        >
          <section
            ref={supportDialog}
            role="dialog"
            tabIndex={-1}
            aria-modal="true"
            aria-labelledby="support-dialog-title"
            aria-describedby="support-dialog-description"
            className="max-h-[calc(100dvh-32px)] w-full max-w-[620px] overflow-y-auto rounded-[18px] border border-[color:var(--line-strong)] bg-[color:var(--panel)] shadow-[0_28px_80px_rgba(18,19,15,.28)]"
          >
            <LiquidGlassLayers variant="dialog" />
            <header className="flex items-start justify-between gap-4 border-b hairline p-5 sm:p-6">
              <div>
                <div className="flex items-center gap-2 text-sm font-medium text-[color:var(--muted)]">
                  <Heart size={18} weight="fill" />支持 AI Price Memory
                </div>
                <h2 id="support-dialog-title" className="mt-2 text-2xl font-semibold tracking-[-.04em]">请作者喝杯咖啡</h2>
                <p id="support-dialog-description" className="mt-2 max-w-lg text-sm leading-6 text-[color:var(--muted)]">
                  完全自愿，不影响任何功能使用。请核对支付页面信息，金额由你决定。
                </p>
              </div>
              <button
                ref={closeButtonRef}
                type="button"
                onClick={closeSupport}
                aria-label="关闭支持作者窗口"
                className="icon-bloom grid h-10 w-10 shrink-0 place-items-center rounded-full border hairline"
              >
                <X size={19} />
              </button>
            </header>

            <div className="grid gap-6 p-5 sm:grid-cols-[1fr_260px] sm:p-6">
              <div>
                <p className="text-sm font-medium">选择支付方式</p>
                <div className="mt-3 grid gap-2">
                  {SUPPORT_METHODS.map((method) => (
                    <button
                      key={method.id}
                      type="button"
                      onClick={() => setActiveMethodId(method.id)}
                      aria-pressed={activeMethod.id === method.id}
                      className={`tactile rounded-[10px] border px-4 py-3 text-left text-sm font-medium ${
                        activeMethod.id === method.id
                          ? "border-[color:var(--ink)] bg-[color:var(--ink)] text-[color:var(--panel)]"
                          : "hairline bg-[color:var(--panel)] text-[color:var(--ink)]"
                      }`}
                    >
                      {method.label}
                    </button>
                  ))}
                </div>
                <div className="mt-5 rounded-[10px] border hairline bg-[color:var(--panel)] p-4 text-sm leading-6">
                  <p className="text-[color:var(--muted)]">支付前请核对支付页面信息。本站不会记录你的支付信息。</p>
                </div>
              </div>

              <div className="flex flex-col items-center rounded-[10px] border hairline bg-[color:var(--panel)] p-4 text-center">
                <img
                  src={activeMethod.qrUrl}
                  alt={`${activeMethod.label}支持作者二维码`}
                  width={228}
                  height={228}
                  className="aspect-square w-full max-w-[228px] object-contain"
                />
                <p className="mt-3 text-sm font-medium">使用{activeMethod.label}扫码</p>
                <p className="mt-1 text-xs leading-5 text-[color:var(--muted)]">不预设金额，谢谢你的支持。</p>
              </div>
            </div>
          </section>
        </div>
      )}
    </>
  );
}
