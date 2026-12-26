"use client";

import type { MouseEvent } from "react";
import { useEffect, useRef, useState } from "react";
import { ArrowSquareOut, Flag, ShieldWarning, X } from "@phosphor-icons/react";
import { ShopAlipayPacket } from "@/components/alipay-packet";
import { dismissGlassDialog, LiquidGlassLayers } from "@/components/motion/liquid-glass";
import {
  QUICK_FEEDBACK_OPTIONS,
  buildQuickFeedbackPayload,
  submitQuickFeedback,
  type QuickFeedbackKind,
} from "@/lib/offer-feedback";
import {
  dismissShopRiskToday,
  extractTargetHost,
  isMiddleMouseButton,
  isSafeExternalShopUrl,
  isShopRiskDismissedToday,
} from "@/lib/shop-risk-consent";

const apiBase = process.env.NEXT_PUBLIC_API_BASE_URL || "";

export type ShopRiskTarget = {
  url: string;
  shopName?: string;
  itemName?: string;
  offerId?: number;
  productSlug?: string;
  onConfirmClick?: () => void;
};

type Listener = (target: ShopRiskTarget) => void;
const listeners = new Set<Listener>();

function openShopRiskModal(target: ShopRiskTarget): boolean {
  if (listeners.size === 0) return false;
  for (const listener of listeners) {
    listener(target);
  }
  return true;
}

/**
 * Intercept a third-party shop link click to show the disclaimer modal unless
 * the user already dismissed it today. When bypassed, fires onConfirmClick
 * immediately and lets the native anchor open in a new tab.
 */
export function handleShopOutboundClick(
  event: MouseEvent<HTMLAnchorElement>,
  target: ShopRiskTarget,
): void {
  if (!isSafeExternalShopUrl(target.url)) {
    event.preventDefault();
    return;
  }
  if (isShopRiskDismissedToday()) {
    target.onConfirmClick?.();
    return;
  }
  if (openShopRiskModal(target)) {
    event.preventDefault();
  } else {
    target.onConfirmClick?.();
  }
}

/**
 * Intercept middle-click (button === 1) on third-party shop links so users who
 * have not dismissed the disclaimer today still see the risk modal.
 */
export function handleShopOutboundAuxClick(
  event: MouseEvent<HTMLAnchorElement>,
  target: ShopRiskTarget,
): void {
  if (!isMiddleMouseButton(event.button)) return;
  handleShopOutboundClick(event, target);
}

export function ShopRiskModalHost({ showPacket = false }: { showPacket?: boolean }) {
  const [target, setTarget] = useState<ShopRiskTarget | null>(null);
  const [skipToday, setSkipToday] = useState(false);
  const [submittingFeedback, setSubmittingFeedback] = useState<QuickFeedbackKind | null>(null);
  const [sentFeedback, setSentFeedback] = useState<QuickFeedbackKind[]>([]);
  const [feedbackNotice, setFeedbackNotice] = useState<{ tone: "success" | "warning" | "danger"; text: string } | null>(null);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const targetGenRef = useRef(0);

  useEffect(() => {
    const listener: Listener = (nextTarget) => {
      targetGenRef.current += 1;
      previousFocusRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      setSkipToday(false);
      setSubmittingFeedback(null);
      setSentFeedback([]);
      setFeedbackNotice(null);
      setTarget(nextTarget);
    };
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  }, []);

  useEffect(() => {
    const node = dialogRef.current;
    if (!target || !node) return;
    if (!node.open) {
      node.showModal();
    }
    return () => {
      if (node.open) node.close();
      previousFocusRef.current?.focus();
    };
  }, [target]);

  if (!target) return null;

  const host = extractTargetHost(target.url);
  const close = () => {
    targetGenRef.current += 1;
    dismissGlassDialog(dialogRef.current, () => setTarget(null));
  };

  const handleConfirm = () => {
    if (skipToday) {
      dismissShopRiskToday();
    }
    target.onConfirmClick?.();
    targetGenRef.current += 1;
    setTarget(null);
  };

  const handleFeedback = async (kind: QuickFeedbackKind) => {
    if (typeof target.offerId !== "number" || submittingFeedback || sentFeedback.includes(kind)) return;
    const gen = targetGenRef.current;
    setSubmittingFeedback(kind);
    setFeedbackNotice(null);
    const status = await submitQuickFeedback(
      apiBase,
      buildQuickFeedbackPayload({
        offerId: target.offerId,
        productSlug: target.productSlug,
        kind,
      }),
    );
    if (targetGenRef.current !== gen) return;
    setSubmittingFeedback(null);
    if (status === "sent") {
      setSentFeedback((prev) => (prev.includes(kind) ? prev : [...prev, kind]));
      setFeedbackNotice({
        tone: "success",
        text: kind === "misclassified"
          ? "已收到分类纠错，已加入优先复审队列。"
          : "已收到异常反馈，将在后台优先核验。",
      });
    } else if (status === "limited") {
      setFeedbackNotice({ tone: "warning", text: "反馈过于频繁，请稍后再试。" });
    } else {
      setFeedbackNotice({ tone: "danger", text: "反馈提交失败，请稍后重试。" });
    }
  };

  return (
    <dialog
      ref={dialogRef}
      className="shop-risk-dialog"
      aria-labelledby="shop-risk-dialog-title"
      onCancel={(event) => {
        event.preventDefault();
        close();
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget) {
          close();
        }
      }}
    >
      <div className="shop-risk-dialog-card">
        <LiquidGlassLayers variant="dialog" />
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <span className="shop-risk-icon" aria-hidden="true">
              <ShieldWarning size={20} weight="fill" />
            </span>
            <div>
              <h2 id="shop-risk-dialog-title" className="text-base font-semibold text-[color:var(--ink)]">
                第三方店铺购买风险提示
              </h2>
              <p className="text-xs text-[color:var(--muted)]">
                非本网站售卖 · 即将前往外部站点
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={close}
            aria-label="关闭提示"
            className="icon-bloom grid h-9 w-9 shrink-0 place-items-center rounded-full border border-transparent text-[color:var(--muted)] hover:text-[color:var(--ink)]"
          >
            <X size={17} />
          </button>
        </div>

        {(target.shopName || host || target.itemName) && (
          <div className="mt-4 rounded-[10px] border border-[color:var(--line)] bg-[color:var(--subtle)] px-3.5 py-2.5 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              {target.shopName ? (
                <span className="font-semibold text-[color:var(--ink)]">{target.shopName}</span>
              ) : null}
              {host ? (
                <span className="mono text-[color:var(--muted)]">{host}</span>
              ) : null}
            </div>
            {target.itemName ? (
              <p className="mt-1 line-clamp-2 text-[color:var(--muted)]">{target.itemName}</p>
            ) : null}
          </div>
        )}

        {showPacket && <ShopAlipayPacket />}

        <ul className="mt-4 space-y-2 text-sm leading-6 text-[color:var(--muted)]">
          <li>
            • 该商品由<strong className="font-semibold text-[color:var(--ink)]">第三方店铺独立售卖与发货</strong>，并非 AI Price Memory（本站）自营或担保。
          </li>
          <li>
            • 下单前请核对店铺信誉、交付方式、质保与退款规则，谨慎辨别异常低价。
          </li>
          <li>
            • 支付、交付及售后纠纷均由原店铺负责，请妥善保留订单号与交易凭证。
          </li>
        </ul>

        {typeof target.offerId === "number" && (
          <div className="offer-quick-feedback mt-4">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="inline-flex items-center gap-1 text-xs text-[color:var(--muted)]">
                <Flag size={13} aria-hidden="true" />
                遇到异常？一键反馈：
              </span>
              {QUICK_FEEDBACK_OPTIONS.map((option) => {
                const alreadySent = sentFeedback.includes(option.key);
                const busy = submittingFeedback === option.key;
                return (
                  <button
                    key={option.key}
                    type="button"
                    disabled={Boolean(submittingFeedback) || alreadySent}
                    onClick={() => void handleFeedback(option.key)}
                    className={`offer-feedback-chip${alreadySent ? " is-sent" : ""}`}
                  >
                    {busy ? "提交中…" : alreadySent ? `已反馈${option.label}` : option.label}
                  </button>
                );
              })}
            </div>
            {feedbackNotice && (
              <p
                role={feedbackNotice.tone === "success" ? "status" : "alert"}
                className={`mt-1.5 text-xs ${
                  feedbackNotice.tone === "success"
                    ? "text-[color:var(--success)]"
                    : feedbackNotice.tone === "warning"
                      ? "text-[color:var(--warning)]"
                      : "text-[color:var(--danger)]"
                }`}
              >
                {feedbackNotice.text}
              </p>
            )}
          </div>
        )}

        <label className="mt-4 flex cursor-pointer items-center gap-2 text-xs text-[color:var(--muted)] select-none">
          <input
            type="checkbox"
            checked={skipToday}
            onChange={(event) => setSkipToday(event.target.checked)}
            className="h-4 w-4 accent-[color:var(--ink)]"
          />
          <span>今日不再提醒</span>
        </label>

        <div className="shop-risk-actions mt-5 flex flex-wrap items-center justify-end gap-2.5">
          <button type="button" onClick={close} className="button-secondary">
            取消
          </button>
          <a
            href={target.url}
            target="_blank"
            rel="nofollow noreferrer"
            onClick={handleConfirm}
            onAuxClick={(event) => {
              if (isMiddleMouseButton(event.button)) {
                handleConfirm();
              }
            }}
            className="button-primary tactile inline-flex items-center gap-1.5"
          >
            <span>知晓风险，前往原店铺</span>
            <ArrowSquareOut size={16} aria-hidden="true" />
          </a>
        </div>
      </div>
    </dialog>
  );
}
