"use client";

import { useEffect, useRef, useState } from "react";
import { TrendChart } from "@/components/trend-chart";
import { PriceHistory } from "@/components/price-history";
import type { PriceTrendPoint, ProductHistory } from "@/lib/types";

function isPriceValue(value: unknown) {
  return value === null || (typeof value === "string" && value.trim() !== "" && Number.isFinite(Number(value)));
}

function isPriceTrendPoint(value: unknown): value is PriceTrendPoint {
  if (!value || typeof value !== "object") return false;
  const point = value as Record<string, unknown>;
  return typeof point.bucket_at === "string"
    && Number.isFinite(Date.parse(point.bucket_at))
    && typeof point.price_currency === "string"
    && point.price_currency.length > 0
    && isPriceValue(point.trusted_lowest_price)
    && isPriceValue(point.median_price)
    && Number.isInteger(point.in_stock_count)
    && Number.isInteger(point.observation_count)
    && Number(point.in_stock_count) >= 0
    && Number(point.observation_count) >= 0;
}

export function ProductHistoryPanel({
  slug,
  sourcePlatform = "",
  previewEmpty = false,
  days,
}: {
  slug: string;
  sourcePlatform?: string;
  previewEmpty?: boolean;
  days?: number;
}) {
  const panelRef = useRef<HTMLDivElement>(null);
  const [trend, setTrend] = useState<PriceTrendPoint[] | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [pending, setPending] = useState(false);
  const [attempt, retry] = useState(0);

  useEffect(() => {
    if (!days || previewEmpty) return;
    const day = 86_400_000;
    const timer = window.setTimeout(() => retry(value => value + 1), day - Date.now() % day + 1000);
    return () => window.clearTimeout(timer);
  }, [attempt, days, previewEmpty]);

  useEffect(() => {
    setTrend(previewEmpty ? [] : null);
    setLoadError(false);
    setPending(false);
    if (previewEmpty) return;
    const target = panelRef.current;
    if (!target) return;
    let active = true;
    let requested = false;
    let pendingRetries = 0;
    let retryTimer: number | undefined;
    const controller = new AbortController();

    const load = async () => {
      if (requested) return;
      requested = true;
      try {
        const query = new URLSearchParams();
        if (sourcePlatform) query.set("source_platform", sourcePlatform);
        const suffix = query.toString() ? `?${query}` : "";
        const response = await fetch(`/api/v1/products/${encodeURIComponent(slug)}/history${suffix}`, { cache: "no-store", signal: controller.signal });
        if (response.status === 202) {
          if (!active) return;
          setPending(true);
          if (pendingRetries++ < 6) {
            retryTimer = window.setTimeout(() => { requested = false; void load(); }, 5000);
          } else {
            setLoadError(true);
          }
          return;
        }
        if (!response.ok) throw new Error(`API ${response.status}`);
        const data = await response.json() as Partial<ProductHistory>;
        if (!Array.isArray(data.trend) || !data.trend.every(isPriceTrendPoint)) throw new Error("Invalid history response");
        if (active) { setPending(false); setTrend(data.trend); }
      } catch {
        if (active) setLoadError(true);
      }
    };

    if (!("IntersectionObserver" in window)) {
      void load();
      return () => {
        active = false;
        controller.abort();
        window.clearTimeout(retryTimer);
      };
    }

    const observer = new IntersectionObserver(([entry]) => {
      if (!entry?.isIntersecting) return;
      void load();
      observer.disconnect();
    }, { rootMargin: "400px 0px" });
    observer.observe(target);
    return () => {
      active = false;
      observer.disconnect();
      controller.abort();
      window.clearTimeout(retryTimer);
    };
  }, [previewEmpty, slug, sourcePlatform, attempt]);

  if (previewEmpty) return <PriceHistory points={[]} />;
  let content;
  if (loadError) {
    content = (
      <div className="trend-message" role="alert">
        {pending ? "历史价格正在更新" : "历史价格暂时无法加载"}
        <button type="button" className="button-tertiary" onClick={() => retry(attempt + 1)}>重新加载</button>
      </div>
    );
  } else if (trend === null) {
    content = <div className="trend-message" role="status" aria-busy="true">{pending ? "历史价格正在更新…" : "正在加载历史价格…"}</div>;
  } else if (days) {
    content = <TrendChart key={days} points={trend} days={days} />;
  } else {
    content = <PriceHistory points={trend} />;
  }
  return <div ref={panelRef} className={days ? "home-history" : undefined}>{content}</div>;
}
