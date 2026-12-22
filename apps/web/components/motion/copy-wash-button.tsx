"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { Check, Copy, WarningCircle } from "@phosphor-icons/react";
import { copyToClipboard } from "@/lib/spring";

type CopyStatus = "idle" | "copied" | "failed";

export interface CopyWashButtonProps {
  text: string;
  label?: string;
  copiedLabel?: string;
  failedLabel?: string;
  icon?: ReactNode;
  iconSize?: number;
  className?: string;
  ariaLabel?: string;
  title?: string;
  resetMs?: number;
  onCopied?: () => void;
  onCopyFailed?: () => void;
}

function renderStatusIcon(status: CopyStatus, iconSize: number, customIcon?: ReactNode): ReactNode {
  if (status === "copied") return <Check size={iconSize} weight="bold" />;
  if (status === "failed") return <WarningCircle size={iconSize} weight="fill" />;
  return customIcon ?? <Copy size={iconSize} />;
}

/**
 * Bencho Copy Color-Wash Pill (`subhanhq-agent-copy`).
 * Fixed min-width prevents button jitter when switching between Copy / Copied,
 * while a compositor-only scaleX color wash sweeps behind the icon/label.
 */
export function CopyWashButton({
  text,
  label = "复制",
  copiedLabel = "已复制",
  failedLabel = "请手动复制",
  icon,
  iconSize = 14,
  className = "",
  ariaLabel,
  title,
  resetMs = 2000,
  onCopied,
  onCopyFailed,
}: CopyWashButtonProps) {
  const [status, setStatus] = useState<CopyStatus>("idle");
  const timerRef = useRef<number | undefined>(undefined);
  const mountedRef = useRef(true);
  const requestIdRef = useRef(0);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      requestIdRef.current += 1;
      if (timerRef.current !== undefined) {
        window.clearTimeout(timerRef.current);
        timerRef.current = undefined;
      }
    };
  }, []);

  const handleClick = async () => {
    if (!text) return;
    const reqId = requestIdRef.current + 1;
    requestIdRef.current = reqId;
    if (timerRef.current !== undefined) {
      window.clearTimeout(timerRef.current);
      timerRef.current = undefined;
    }

    const ok = await copyToClipboard(text);
    if (!mountedRef.current || requestIdRef.current !== reqId) return;

    if (ok) {
      setStatus("copied");
      onCopied?.();
      timerRef.current = window.setTimeout(() => {
        if (mountedRef.current && requestIdRef.current === reqId) setStatus("idle");
      }, resetMs);
    } else {
      setStatus("failed");
      onCopyFailed?.();
      timerRef.current = window.setTimeout(() => {
        if (mountedRef.current && requestIdRef.current === reqId) setStatus("idle");
      }, Math.max(resetMs, 3500));
    }
  };

  const labels: Record<CopyStatus, string> = {
    idle: label,
    copied: copiedLabel,
    failed: failedLabel,
  };

  return (
    <button
      type="button"
      onClick={() => void handleClick()}
      aria-label={ariaLabel}
      title={title}
      data-copied={status === "copied" ? "true" : undefined}
      data-copy-failed={status === "failed" ? "true" : undefined}
      className={`copy-wash ${className}`.trim()}
    >
      <span className="copy-wash-icon" aria-hidden="true">
        {renderStatusIcon(status, iconSize, icon)}
      </span>
      <span className="copy-wash-label" aria-live="polite">
        {labels[status]}
      </span>
    </button>
  );
}
