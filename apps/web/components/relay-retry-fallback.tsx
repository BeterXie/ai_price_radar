"use client";

import { useEffect, useRef, useState, useTransition } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { IS_PRIMARY_SITE, promoApiPath } from "@/lib/brands";

const apiBase = process.env.NEXT_PUBLIC_API_BASE_URL || "";

export function RelayRetryFallback({ advertiseEnabled }: { advertiseEnabled: boolean }) {
  const router = useRouter();
  const [status, setStatus] = useState<"retrying" | "failed">("retrying");
  const [refreshPending, startRefresh] = useTransition();
  const refreshTriggeredRef = useRef(false);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), 8000);
    fetch(IS_PRIMARY_SITE ? "/relays/version" : `${apiBase}${promoApiPath("/relays")}`, { cache: "no-store", signal: controller.signal })
      .then((res) => (res.ok ? res.json() : Promise.reject(new Error("relay retry"))))
      .then((data) => {
        if (!active) return;
        if (data && (IS_PRIMARY_SITE ? typeof data.revision === "string" : Array.isArray(data.items) && data.items.length > 0)) {
          refreshTriggeredRef.current = true;
          startRefresh(() => router.refresh());
        } else {
          setStatus("failed");
        }
      })
      .catch(() => {
        if (active) setStatus("failed");
      })
      .finally(() => window.clearTimeout(timer));
    return () => {
      active = false;
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [router]);

  // If the server refresh finishes while this fallback is still mounted, the
  // SSR fetch failed again — surface the manual retry state instead of spinning.
  useEffect(() => {
    if (refreshTriggeredRef.current && !refreshPending) {
      setStatus("failed");
    }
  }, [refreshPending]);

  const Heading = IS_PRIMARY_SITE ? "h1" : "h2";

  if (status === "retrying") {
    return (
      <section className="empty-state" role="status" aria-busy="true">
        <Heading className="text-2xl font-semibold text-[color:var(--ink)]">{IS_PRIMARY_SITE ? "正在加载 AI 服务…" : "正在加载中转站目录…"}</Heading>
        <p className="mt-3 text-sm leading-6">正在同步最新探活与分组倍率数据。</p>
      </section>
    );
  }

  return (
    <section className="empty-state" role="status">
      <Heading className="text-2xl font-semibold text-[color:var(--ink)]">{IS_PRIMARY_SITE ? "AI 服务暂时无法加载" : "中转站目录暂时无法加载"}</Heading>
      <p className="mt-3 text-sm leading-6">可以稍后刷新，或先浏览报价目录中的“中转 / 反代”形态商品。</p>
      <div className="mt-6 flex flex-wrap gap-3">
        <button
          type="button"
          onClick={() => {
            refreshTriggeredRef.current = true;
            setStatus("retrying");
            startRefresh(() => router.refresh());
          }}
          className="button-primary"
        >
          重新加载
        </button>
        <Link href="/products?comparable=false&delivery_type=relay_api" className="button-secondary">查看中转类报价</Link>
        {advertiseEnabled ? <Link href="/advertise" className="button-secondary">申请收录 / 商务合作</Link> : null}
      </div>
    </section>
  );
}
