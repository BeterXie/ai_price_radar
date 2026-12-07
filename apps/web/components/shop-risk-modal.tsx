"use client";

import type { MouseEvent } from "react";
import { useEffect, useRef, useState } from "react";
import { ArrowSquareOut, ShieldWarning, X } from "@phosphor-icons/react";
import {
  dismissShopRiskToday,
  extractTargetHost,
  isMiddleMouseButton,
  isSafeExternalShopUrl,
  isShopRiskDismissedToday,
} from "@/lib/shop-risk-consent";

export type ShopRiskTarget = {
  url: string;
  shopName?: string;
  itemName?: string;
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

export function ShopRiskModalHost() {
  const [target, setTarget] = useState<ShopRiskTarget | null>(null);
  const [skipToday, setSkipToday] = useState(false);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const listener: Listener = (nextTarget) => {
      previousFocusRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      setSkipToday(false);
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
  const close = () => setTarget(null);

  const handleConfirm = () => {
    if (skipToday) {
      dismissShopRiskToday();
    }
    target.onConfirmClick?.();
    setTarget(null);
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
            className="grid h-8 w-8 shrink-0 place-items-center rounded-lg border border-transparent text-[color:var(--muted)] hover:border-[color:var(--line)] hover:bg-[color:var(--subtle)] hover:text-[color:var(--ink)]"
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

        <label className="mt-4 flex cursor-pointer items-center gap-2 text-xs text-[color:var(--muted)] select-none">
          <input
            type="checkbox"
            checked={skipToday}
            onChange={(event) => setSkipToday(event.target.checked)}
            className="h-4 w-4 accent-[color:var(--ink)]"
          />
          <span>今日不再提醒</span>
        </label>

        <div className="mt-5 flex flex-wrap items-center justify-end gap-2.5">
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
