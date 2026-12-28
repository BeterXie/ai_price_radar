"use client";

import { useEffect, useState, useTransition } from "react";
import { useRouter } from "next/navigation";

export function RelayRefresh({ revision, stale = false }: { revision?: string; stale?: boolean }) {
  const router = useRouter();
  const [seconds, setSeconds] = useState(60);
  const [refreshing, startTransition] = useTransition();

  useEffect(() => {
    if (revision) {
      let controller: AbortController | undefined;
      let disposed = false;
      const check = async () => {
        if (document.visibilityState !== "visible" || controller) return;
        controller = new AbortController();
        const timeout = window.setTimeout(() => controller?.abort(), 5000);
        try {
          const response = await fetch("/relays/version", { cache: "no-store", signal: controller.signal });
          if (!response.ok) return;
          const next = await response.json() as { revision: string | null; stale: boolean | null };
          if (!disposed && typeof next.revision === "string" && next.revision.length > 0 &&
              (next.revision !== revision || (typeof next.stale === "boolean" && next.stale !== stale))) {
            startTransition(() => router.refresh());
          }
        } catch { /* The current snapshot remains readable during a transient outage. */ }
        finally { window.clearTimeout(timeout); controller = undefined; }
      };
      const timer = window.setInterval(check, 60_000);
      document.addEventListener("visibilitychange", check);
      return () => {
        disposed = true;
        controller?.abort();
        window.clearInterval(timer);
        document.removeEventListener("visibilitychange", check);
      };
    }
    let nextRefresh = Date.now() + 60_000;
    const timer = window.setInterval(() => {
      const remaining = Math.max(0, Math.ceil((nextRefresh - Date.now()) / 1000));
      setSeconds(remaining);
      if (remaining === 0 && document.visibilityState === "visible") {
        nextRefresh = Date.now() + 60_000;
        startTransition(() => router.refresh());
      }
    }, 1000);
    return () => window.clearInterval(timer);
  }, [router, revision, stale]);

  return <span className="text-xs text-[color:var(--muted)]">每小时探测{refreshing ? " · 更新中…" : !revision ? ` · ${seconds} 秒后刷新页面` : ""}</span>;
}
