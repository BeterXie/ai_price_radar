"use client";

import { useEffect, useRef, useState } from "react";
import { Sparkle } from "@phosphor-icons/react";
import { ALL_PRODUCTS } from "@/lib/catalog";

type Review = {
  offer_id: number;
  current_slug: string | null;
  rule_slug: string | null;
  suggestion: string | null;
  confidence: number | null;
  needs_review: boolean;
};

function productName(slug: string | null) {
  if (!slug) return "未归类";
  const product = ALL_PRODUCTS.find(item => item.slug === slug);
  return product ? `${product.brand} · ${product.label}` : slug;
}

export function OfferClassificationReview({ api, headers, offerId, currentSlug }: {
  api: string;
  headers: Record<string, string>;
  offerId: number;
  currentSlug: string | null;
}) {
  const [review, setReview] = useState<Review | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);

  async function requestReview() {
    if (pending) return;
    setPending(true);
    setError("");
    const request = new AbortController();
    controller.current = request;
    const timer = window.setTimeout(() => request.abort(), 15000);
    try {
      const response = await fetch(`${api}/api/v1/admin/offers/${offerId}/classification-review`, {
        method: "POST", headers, signal: request.signal, redirect: "error",
      });
      const result = await response.json();
      if (!response.ok) {
        setError(typeof result.detail === "string" ? result.detail : "复核失败，请稍后重试。");
      } else if (result.offer_id !== offerId || result.current_slug !== currentSlug) {
        setError("分类已变化，请刷新报价后复核。");
      } else {
        setReview(result);
      }
    } catch {
      setError("未能取得复核结果，请稍后重试。");
    } finally {
      window.clearTimeout(timer);
      setPending(false);
    }
  }

  return (
    <div className="mt-2 text-xs text-[color:var(--muted)]">
      <button type="button" disabled={pending} onClick={() => void requestReview()}
        title="仅将商品标题和类目中的已知关键词交给 Jev 判断。复核不会修改报价。"
        className="tactile inline-flex min-h-9 items-center gap-1.5 rounded-[10px] border hairline bg-[color:var(--panel)] px-3 font-medium text-[color:var(--ink)] hover:bg-[color:var(--subtle)] disabled:opacity-50">
        <Sparkle size={15} aria-hidden />{pending ? "正在复核…" : "Jev 复核"}
      </button>
      <div role="status" aria-busy={pending}>
        {error && <p className="mt-2 text-[color:var(--danger)]">{error}</p>}
        {review && !error && !pending && (
          <div className="mt-2 space-y-1 rounded-[10px] bg-[color:var(--subtle)] px-3 py-2 leading-relaxed">
            <p>规则判断　{productName(review.rule_slug)}</p>
            <p className="font-medium text-[color:var(--ink)]">
              Jev 建议　{review.suggestion ? productName(review.suggestion) : "信息不足"}
              {review.suggestion && review.confidence !== null && ` · 置信度 ${Math.round(review.confidence * 100)}%`}
            </p>
            <p>{review.needs_review ? "请人工核对，原分类未更改。" : "与当前分类一致，未修改报价。"}</p>
          </div>
        )}
      </div>
    </div>
  );
}
