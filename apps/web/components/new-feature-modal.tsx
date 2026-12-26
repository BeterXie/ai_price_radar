"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { ArrowRight, Flask, Sparkle, X } from "@phosphor-icons/react";
import { releaseGlobalOverlay, tryAcquireGlobalOverlay } from "@/lib/global-overlay";
import { SKILLS_CATEGORY_HREF } from "@/lib/mobile-tabbar";
import { dismissGlassDialog, LiquidGlassLayers } from "@/components/motion/liquid-glass";

const FEATURE_STORAGE_KEY = "apr:feature_notice:skills_benchmark_v3753";
const OVERLAY_OWNER = "feature-notice";
const FOCUSABLE_SELECTOR =
  'a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';

export function NewFeatureModal() {
  const pathname = usePathname();
  const [isOpen, setIsOpen] = useState(false);
  const modalRootRef = useRef<HTMLDivElement | null>(null);
  const dialogRef = useRef<HTMLDivElement | null>(null);

  const handleDismiss = useCallback(() => {
    try {
      localStorage.setItem(FEATURE_STORAGE_KEY, "1");
    } catch {
      // Storage might be unavailable.
    }
    setIsOpen(false);
    releaseGlobalOverlay(OVERLAY_OWNER);
  }, []);

  const dismiss = useCallback(() => dismissGlassDialog(dialogRef.current, handleDismiss), [handleDismiss]);

  useEffect(() => {
    try {
      if (typeof window === "undefined") return;
      // If already dismissed, never show again
      if (localStorage.getItem(FEATURE_STORAGE_KEY)) return;
      // Don't show if user is already browsing the skills section or admin
      if (pathname.startsWith("/skills") || pathname.startsWith("/tools") || pathname.startsWith("/admin")) {
        setIsOpen(false);
        releaseGlobalOverlay(OVERLAY_OWNER);
        return;
      }

      let retryTimer: number | undefined;
      const openWhenAvailable = () => {
        try {
          if (!localStorage.getItem(FEATURE_STORAGE_KEY) && !document.querySelector('dialog[open], [aria-modal="true"]') && tryAcquireGlobalOverlay(OVERLAY_OWNER)) {
            setIsOpen(true);
          } else if (!localStorage.getItem(FEATURE_STORAGE_KEY)) {
            retryTimer = window.setTimeout(openWhenAvailable, 5_000);
          }
        } catch {
          // Ignore storage errors
        }
      };
      const timer = window.setTimeout(openWhenAvailable, 30_000);

      return () => {
        window.clearTimeout(timer);
        if (retryTimer !== undefined) window.clearTimeout(retryTimer);
      };
    } catch {
      return;
    }
  }, [pathname]);

  useEffect(() => () => releaseGlobalOverlay(OVERLAY_OWNER), []);

  useEffect(() => {
    if (!isOpen) return;
    const previouslyFocused = document.activeElement as HTMLElement | null;
    const originalOverflow = document.body.style.overflow;
    const inertedSiblings = Array.from(document.body.children)
      .filter((element): element is HTMLElement => element instanceof HTMLElement && element !== modalRootRef.current)
      .map((element) => ({ element, wasInert: element.hasAttribute("inert") }));
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        dismiss();
        return;
      }
      if (event.key !== "Tab" || !dialogRef.current) return;
      const focusable = Array.from(dialogRef.current.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR));
      if (focusable.length === 0) {
        event.preventDefault();
        dialogRef.current.focus();
        return;
      }
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    document.body.style.overflow = "hidden";
    inertedSiblings.forEach(({ element }) => element.setAttribute("inert", ""));
    document.addEventListener("keydown", handleKeyDown);
    dialogRef.current?.focus();
    return () => {
      document.body.style.overflow = originalOverflow;
      inertedSiblings.forEach(({ element, wasInert }) => {
        if (!wasInert) element.removeAttribute("inert");
      });
      document.removeEventListener("keydown", handleKeyDown);
      previouslyFocused?.focus();
    };
  }, [dismiss, isOpen]);

  if (!isOpen) return null;

  return (
    <div
      ref={modalRootRef}
      role="presentation"
      className="fixed inset-0 z-50 flex items-end sm:items-center justify-center p-4 sm:p-6"
    >
      {/* Dimmed backdrop */}
      <div
        className="bencho-backdrop fixed inset-0 bg-black/40 backdrop-blur-sm transition-opacity"
        onClick={dismiss}
        aria-hidden="true"
      />

      {/* Modal Dialog Card */}
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="feature-dialog-title"
        tabIndex={-1}
        className="site-dialog feature-dialog"
      >
        <LiquidGlassLayers variant="dialog" />
        <div className="flex items-center justify-between gap-3">
          <span className="inline-flex items-center gap-2 text-sm font-semibold text-[color:var(--muted)]">
            <Flask size={19} aria-hidden />AI 资讯与教程
          </span>
          <button type="button" onClick={dismiss} aria-label="关闭更新提示" className="icon-bloom">
            <X size={19} aria-hidden />
          </button>
        </div>
        <h2 id="feature-dialog-title" className="mt-3 text-xl font-semibold sm:text-2xl">同一个提示词，模型表现如何？</h2>
        <div className="feature-highlights">
          <div>
            <Flask size={20} aria-hidden />
            <div><h3>对比模型输出</h3><p>并排查看不同模型生成的“鹈鹕骑自行车”，比较画面细节和动作。</p></div>
          </div>
          <div>
            <Sparkle size={20} aria-hidden />
            <div><h3>查找开源技能</h3><p>浏览设计、浏览器自动化和代码审查工具，查看安装命令与使用说明。</p></div>
          </div>
        </div>
        <div className="mt-5 flex flex-col gap-2">
          <Link href="/skills/pelican-bicycle-benchmark" onClick={handleDismiss} className="button-primary">
            查看模型对比 <ArrowRight size={16} aria-hidden />
          </Link>
          <Link href={SKILLS_CATEGORY_HREF} onClick={handleDismiss} className="button-secondary">浏览开源技能</Link>
          <button type="button" onClick={dismiss} className="text-sm text-[color:var(--muted)]">关闭提示</button>
        </div>
      </div>
    </div>
  );
}
