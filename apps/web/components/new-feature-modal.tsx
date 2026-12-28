"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { usePathname } from "next/navigation";
import { releaseGlobalOverlay, tryAcquireGlobalOverlay } from "@/lib/global-overlay";
import { dismissGlassDialog, LiquidGlassLayers } from "@/components/motion/liquid-glass";
import { FeatureNoticeContent } from "@/components/feature-notice-content";
import { featureNoticeStorageKey, type FeatureNotice } from "@/lib/feature-notice";

const OVERLAY_OWNER = "feature-notice";
const FOCUSABLE_SELECTOR =
  'a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';

export function NewFeatureModal() {
  const pathname = usePathname();
  const [isOpen, setIsOpen] = useState(false);
  const [notice, setNotice] = useState<FeatureNotice | null>(null);
  const modalRootRef = useRef<HTMLDivElement | null>(null);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const storageKey = notice ? featureNoticeStorageKey(notice.revision) : "";

  useEffect(() => {
    if (pathname.startsWith("/admin")) return;
    let pending: AbortController | null = null;
    const load = () => {
      if (document.hidden) return;
      pending?.abort();
      const controller = new AbortController();
      pending = controller;
      void fetch("/api/v1/feature-notice", { cache: "no-store", signal: controller.signal })
        .then(response => response.ok ? response.json() : Promise.reject(new Error("notice unavailable")))
        .then(value => { if (!controller.signal.aborted) setNotice(value); })
        .catch(() => { if (!controller.signal.aborted) setNotice(null); });
    };
    load();
    document.addEventListener("visibilitychange", load);
    return () => { pending?.abort(); document.removeEventListener("visibilitychange", load); };
  }, [pathname]);

  const handleDismiss = useCallback(() => {
    try {
      if (storageKey) localStorage.setItem(storageKey, "1");
    } catch {
      // Storage might be unavailable.
    }
    setIsOpen(false);
    releaseGlobalOverlay(OVERLAY_OWNER);
  }, [storageKey]);

  const dismiss = useCallback(() => dismissGlassDialog(dialogRef.current, handleDismiss), [handleDismiss]);

  useEffect(() => {
    setIsOpen(false);
    releaseGlobalOverlay(OVERLAY_OWNER);
    if (!notice?.enabled || !notice.title || !storageKey) return;
    try {
      if (typeof window === "undefined") return;
      // If already dismissed, never show again
      if (localStorage.getItem(storageKey)) return;
      if (pathname.startsWith("/admin") || pathname.startsWith("/shops/submit")) {
        setIsOpen(false);
        releaseGlobalOverlay(OVERLAY_OWNER);
        return;
      }

      let retryTimer: number | undefined;
      const openWhenAvailable = () => {
        try {
          if (!document.hidden && !localStorage.getItem(storageKey) && !document.querySelector('dialog[open], [aria-modal="true"]') && tryAcquireGlobalOverlay(OVERLAY_OWNER)) {
            setIsOpen(true);
          } else if (!localStorage.getItem(storageKey)) {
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
  }, [pathname, notice?.enabled, notice?.title, storageKey]);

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

  if (!notice?.enabled || !isOpen) return null;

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
        <FeatureNoticeContent notice={notice} onDismiss={handleDismiss} onDismissAnimated={dismiss} />
      </div>
    </div>
  );
}
