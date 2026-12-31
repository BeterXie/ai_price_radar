"use client";

import { useEffect, useRef, useTransition } from "react";
import { useRouter } from "next/navigation";

export function scheduleCatalogRecovery(refresh: () => void) {
  const { pathname, search } = window.location;
  const events = new AbortController();
  const options = { capture: true, signal: events.signal };
  const cancel = () => {
    window.clearTimeout(timer);
    events.abort();
  };
  const retry = () => {
    if (events.signal.aborted) return;
    if (document.visibilityState !== "visible") {
      document.addEventListener("visibilitychange", retry, options);
      return;
    }
    cancel();
    if (window.location.pathname === pathname && window.location.search === search) refresh();
  };
  const timer = window.setTimeout(retry, 1000);
  // Link transitions, form submits and sorting can start before the URL changes.
  document.addEventListener("click", (event) => {
    const target = event.target as Element | null;
    if (target?.closest?.(".search-clear")) return cancel();
    const link = target?.closest?.<HTMLAnchorElement>("a[href]");
    if (!link || link.hasAttribute("download") || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    if (link.target && !["_self", "_top", "_parent"].includes(link.target.toLowerCase())) return;
    if (link.origin === window.location.origin && link.pathname === pathname && link.search === search && link.hash) return;
    cancel();
  }, options);
  document.addEventListener("submit", cancel, options);
  document.addEventListener("change", (event) => {
    if ((event.target as Element | null)?.matches?.("select[name=sort]")) cancel();
  }, options);
  window.addEventListener("popstate", cancel, options);
  return cancel;
}

export function CatalogRetryButton() {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  return (
    <button type="button" className="button-primary" disabled={pending}
      onClick={() => startTransition(() => router.refresh())}>
      {pending ? "正在读取报价…" : "重新读取报价"}
    </button>
  );
}

export function CatalogTimeoutRecovery() {
  const router = useRouter();
  const attempted = useRef(false);
  const [pending, startTransition] = useTransition();

  useEffect(() => {
    if (attempted.current) return;
    return scheduleCatalogRecovery(() => {
      attempted.current = true;
      startTransition(() => router.refresh());
    });
  }, [router]);

  return <p role="status">{pending ? "正在重新读取报价…" : "筛选条件已保留，可重新读取报价。"}</p>;
}
