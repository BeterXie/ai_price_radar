"use client";

import { FormEvent, useEffect, useId, useRef, useState } from "react";

const API = process.env.NEXT_PUBLIC_API_BASE_URL || "";
const MIN_MESSAGE_LENGTH = 10;
const MAX_MESSAGE_LENGTH = 2000;

export function ReportForm({
  offerId,
  productSlug,
  previewState,
}: {
  offerId?: number;
  productSlug?: string;
  previewState?: "sent" | "limited" | "error";
}) {
  const [message, setMessage] = useState("");
  const [state, setState] = useState<"idle" | "sending" | "sent" | "limited" | "invalid" | "error">(previewState || "idle");
  const fieldId = useId();
  const form = useRef<HTMLFormElement>(null);
  useEffect(() => {
    const element = form.current;
    if (!element || typeof IntersectionObserver === "undefined") return;
    const observer = new IntersectionObserver(([entry]) => {
      element.toggleAttribute("data-in-view", entry.isIntersecting);
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  const length = Array.from(message.trim()).length;
  const canSubmit = length >= MIN_MESSAGE_LENGTH && message.length <= MAX_MESSAGE_LENGTH;
  const remaining = MAX_MESSAGE_LENGTH - message.length;
  let counter = `已输入 ${length} 字`;
  if (length < MIN_MESSAGE_LENGTH) {
    const needed = MIN_MESSAGE_LENGTH - length;
    counter = remaining < needed ? "请删除首尾空格" : `至少 ${MIN_MESSAGE_LENGTH} 字`;
  } else if (remaining === 0) {
    counter = "已达输入上限";
  }
  const sending = state === "sending";
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!canSubmit || sending) return;
    const submittedMessage = message;
    setState("sending");
    try {
      const response = await fetch(`${API}/api/v1/reports`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ offer_id: offerId, product_slug: productSlug, kind: "correction", message: submittedMessage }),
      });
      if (response.ok) {
        setState("sent");
        setMessage((current) => current === submittedMessage ? "" : current);
      } else if (response.status === 429) {
        setState("limited");
      } else if (response.status === 422) {
        setState("invalid");
      } else {
        setState("error");
      }
    } catch {
      setState("error");
    }
  }
  return (
    <form ref={form} onSubmit={submit} className="report-form surface-panel p-5" data-vds-layer="evidence" aria-busy={sending}>
      <label className="text-sm font-medium" htmlFor={fieldId}>发现价格、库存或分类错误？</label>
      <textarea
        id={fieldId}
        aria-describedby={`${fieldId}-info ${fieldId}-count`}
        value={message}
        maxLength={MAX_MESSAGE_LENGTH}
        disabled={sending}
        onChange={(e) => { setMessage(e.target.value); setState("idle"); }}
        className="field mt-3 min-h-28 resize-y text-sm disabled:cursor-wait disabled:opacity-70"
        placeholder="请说明哪一项需要修正，并提供可核验信息。"
      />
      <div className="report-actions">
        <div className="report-hint">
          <span id={`${fieldId}-count`}>{counter}</span>
          <span id={`${fieldId}-info`}>不会原文公开</span>
        </div>
        <button type="submit" disabled={sending || !canSubmit} className="button-primary tactile">
          {sending ? "提交中…" : "提交纠错"}
        </button>
      </div>
      {state === "sent" && <p role="status" className="mt-3 rounded-[9px] bg-[color:var(--success-soft)] px-3 py-2 text-sm text-[color:var(--success)]">已收到纠错。提交内容仅用于审核，不会原文公开。</p>}
      {state === "invalid" && <p role="alert" className="mt-3 rounded-[9px] bg-[color:var(--danger-soft)] px-3 py-2 text-sm text-[color:var(--danger)]">内容未通过校验，请确认长度和关联页面后再提交。</p>}
      {state === "error" && <p role="alert" className="mt-3 rounded-[9px] bg-[color:var(--danger-soft)] px-3 py-2 text-sm text-[color:var(--danger)]">提交失败，输入已保留，请稍后重试。</p>}
      {state === "limited" && <p role="alert" className="mt-3 rounded-[9px] bg-[color:var(--warning-soft)] px-3 py-2 text-sm text-[color:var(--warning)]">提交过于频繁，输入已保留，请稍后重试。</p>}
    </form>
  );
}
