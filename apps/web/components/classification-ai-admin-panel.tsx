"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { PRODUCT_CATEGORIES, PRODUCT_TABS } from "@/lib/catalog";

const API = process.env.NEXT_PUBLIC_API_BASE_URL || "";
const QUEUE_PAGE_SIZE = 30;

type ClassificationAISettings = {
  enabled: boolean;
  base_url: string;
  model: string;
  api_style: "chat_completions" | "responses";
  use_bot_ai_fallback: boolean;
  daily_limit: number;
  min_auto_approve_confidence: number;
  api_key_configured: boolean;
  bot_ai_fallback_available: boolean;
  effective_source: "dedicated" | "bot_ai" | "disabled";
  effective_model: string;
  pending_count: number;
  needs_manual_count: number;
  resolved_count: number;
};

type ClassificationDecisionItem = {
  id: number;
  content_hash: string;
  source_kind: string;
  status: string;
  product_slug: string | null;
  delivery_type: string | null;
  confidence: number;
  reason: string;
  sample_title: string;
  sample_category: string;
  sample_price: string | null;
  source_platform: string;
  rule_slug: string | null;
  review_reasons: string[];
  model_version: string;
  attempts: number;
  last_error: string;
  updated_at: string;
};

const inputClass =
  "mt-2 min-h-11 w-full rounded-[10px] border border-[color:var(--line-strong)] bg-[color:var(--surface)] px-3 text-sm text-[color:var(--ink)] focus:border-[color:var(--ink)] focus:outline-none disabled:opacity-60";

const REASON_LABELS: Record<string, string> = {
  brand_from_category: "仅分类含品牌",
  brand_from_description: "仅详情含品牌",
  context_decided_slug: "上下文改写分类",
  multi_brand_title: "多品牌标题",
  slug_delivery_conflict: "分类与交付冲突",
  service_delivery_conflict: "服务与账号冲突",
  email_delivery_conflict: "邮箱与交付冲突",
  pro_low_price: "Pro 异常低价",
  business_low_price: "Team 异常低价",
  plus_low_price: "Plus 异常低价",
  service_high_price: "接码异常高价",
  virtual_card_high_price: "虚拟卡异常高价",
  user_reported_misclassified: "用户反馈分类不对",
};

function errorMessage(body: { detail?: unknown } | null, fallback: string): string {
  if (typeof body?.detail === "string") return body.detail;
  if (Array.isArray(body?.detail)) {
    const messages = body.detail
      .map((item) => (typeof item?.msg === "string" ? item.msg : ""))
      .filter(Boolean);
    if (messages.length) return messages.join("；");
  }
  return fallback;
}

function effectiveSourceLabel(config: ClassificationAISettings): string {
  if (config.effective_source === "dedicated") {
    return `独立配置生效 · ${config.effective_model}`;
  }
  if (config.effective_source === "bot_ai") {
    return `复用现有 AI · ${config.effective_model}`;
  }
  return "未生效";
}

export function ClassificationAIAdminPanel({ adminKey }: { adminKey: string }) {
  const [saved, setSaved] = useState<ClassificationAISettings | null>(null);
  const [form, setForm] = useState<ClassificationAISettings | null>(null);
  const [apiKey, setApiKey] = useState("");
  const [clearKey, setClearKey] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<"save" | "test" | "run" | null>(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const [queueStatus, setQueueStatus] = useState<"needs_manual" | "pending" | "resolved" | "failed" | "all">("needs_manual");
  const [queueSearch, setQueueSearch] = useState("");
  const [queueOffset, setQueueOffset] = useState(0);
  const [decisions, setDecisions] = useState<ClassificationDecisionItem[]>([]);
  const [queueTotal, setQueueTotal] = useState(0);
  const [queueLoading, setQueueLoading] = useState(false);
  const [queueError, setQueueError] = useState("");
  const [draftSlugById, setDraftSlugById] = useState<Record<number, string>>({});
  const [busyDecisionIds, setBusyDecisionIds] = useState<Record<number, boolean>>({});
  const [queueReloadTick, setQueueReloadTick] = useState(0);
  const queueSeqRef = useRef(0);
  const queueAbortRef = useRef<AbortController | null>(null);
  const dirtyDraftIdsRef = useRef<Set<number>>(new Set());

  const refreshSavedSummary = useCallback(async () => {
    try {
      const response = await fetch(`${API}/api/v1/admin/classification-ai`, {
        headers: { "X-Admin-Key": adminKey },
        cache: "no-store",
      });
      if (!response.ok) return;
      const body = await response.json().catch(() => null);
      if (body) setSaved(body);
    } catch {
      // Ignore background summary refresh errors; form draft stays intact.
    }
  }, [adminKey]);

  const loadConfig = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const response = await fetch(`${API}/api/v1/admin/classification-ai`, {
        headers: { "X-Admin-Key": adminKey },
        cache: "no-store",
      });
      const body = await response.json();
      if (!response.ok) throw new Error(errorMessage(body, "分类 AI 配置读取失败"));
      setSaved(body);
      setForm(body);
      setApiKey("");
      setClearKey(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "分类 AI 配置读取失败");
    } finally {
      setLoading(false);
    }
  }, [adminKey]);

  const loadDecisions = useCallback(async () => {
    queueAbortRef.current?.abort();
    const controller = new AbortController();
    queueAbortRef.current = controller;
    const seq = ++queueSeqRef.current;
    setQueueLoading(true);
    setQueueError("");
    try {
      const params = new URLSearchParams({
        status: queueStatus,
        limit: String(QUEUE_PAGE_SIZE),
        offset: String(queueOffset),
      });
      if (queueSearch.trim()) params.set("q", queueSearch.trim());
      const response = await fetch(`${API}/api/v1/admin/classification-decisions?${params}`, {
        headers: { "X-Admin-Key": adminKey },
        cache: "no-store",
        signal: controller.signal,
      });
      if (seq !== queueSeqRef.current) return;
      const body = await response.json().catch(() => null);
      if (seq !== queueSeqRef.current) return;
      if (!response.ok) {
        setQueueError(errorMessage(body, `灰区分类队列读取失败 (${response.status})`));
        return;
      }
      const rawTotalHeader = response.headers.get("X-Total-Count");
      const parsedTotal = rawTotalHeader !== null ? Number(rawTotalHeader) : Number.NaN;
      const items: ClassificationDecisionItem[] = Array.isArray(body) ? body : [];
      const resolvedTotal = Number.isFinite(parsedTotal) ? parsedTotal : queueOffset + items.length;
      if (queueOffset > 0 && queueOffset >= resolvedTotal) {
        const clampedOffset = resolvedTotal > 0 ? Math.floor((resolvedTotal - 1) / QUEUE_PAGE_SIZE) * QUEUE_PAGE_SIZE : 0;
        setQueueTotal(resolvedTotal);
        setQueueOffset(clampedOffset);
        return;
      }
      setDecisions(items);
      setQueueTotal(resolvedTotal);
      setDraftSlugById((prev) => {
        const next = { ...prev };
        for (const item of items) {
          if (!dirtyDraftIdsRef.current.has(item.id)) {
            const hasVerdict =
              item.status === "resolved" ||
              item.source_kind === "manual_pattern" ||
              Boolean(item.model_version);
            next[item.id] = hasVerdict ? (item.product_slug ?? "") : (item.product_slug ?? item.rule_slug ?? "");
          }
        }
        return next;
      });
    } catch (err) {
      if (controller.signal.aborted || seq !== queueSeqRef.current) return;
      setQueueError(err instanceof Error ? err.message : "灰区分类队列网络请求失败，请重试。");
    } finally {
      if (seq === queueSeqRef.current) {
        setQueueLoading(false);
      }
    }
  }, [adminKey, queueStatus, queueSearch, queueOffset, queueReloadTick]);

  useEffect(() => {
    void loadConfig();
  }, [loadConfig]);

  useEffect(() => {
    void loadDecisions();
    return () => {
      queueAbortRef.current?.abort();
    };
  }, [loadDecisions]);

  function change(patch: Partial<ClassificationAISettings>) {
    setForm((current) => (current ? { ...current, ...patch } : current));
    setMessage("");
    setError("");
  }

  async function submit(action: "save" | "test") {
    if (!form || loading || busy) return;
    setError("");
    setMessage("");
    const replacing = apiKey.trim();
    if (
      saved?.api_key_configured &&
      form.base_url.trim().replace(/\/+$/, "") !== saved.base_url &&
      !replacing &&
      !clearKey
    ) {
      setError("更换接口地址时，请同时填写该接口的密钥，或清除旧密钥。");
      return;
    }
    setBusy(action);
    try {
      const response = await fetch(
        `${API}/api/v1/admin/classification-ai${action === "test" ? "/test" : ""}`,
        {
          method: action === "test" ? "POST" : "PUT",
          headers: { "X-Admin-Key": adminKey, "Content-Type": "application/json" },
          body: JSON.stringify({
            enabled: form.enabled,
            base_url: form.base_url.trim(),
            model: form.model.trim(),
            api_style: form.api_style,
            use_bot_ai_fallback: form.use_bot_ai_fallback,
            daily_limit: Number(form.daily_limit) || 300,
            min_auto_approve_confidence: Number(form.min_auto_approve_confidence) || 85,
            api_key: replacing || null,
            clear_api_key: clearKey,
          }),
        }
      );
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error(errorMessage(body, action === "test" ? "测试失败，请重试。" : "保存失败，请重试。"));
      }
      if (action === "save") {
        setSaved(body);
        setForm(body);
        setApiKey("");
        setClearKey(false);
        setMessage("分类仲裁 AI 配置已保存并实时生效。");
      } else {
        const verdict = body?.verdict;
        const summary = verdict
          ? ` 返回判定：${verdict.product_slug || "未归类"} / ${verdict.delivery_type}（置信度 ${verdict.confidence}%，${verdict.reason || "无说明"}）`
          : "";
        setMessage(`${body?.message || "测试通过。"}${summary}`);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "网络请求失败，请重试。");
    } finally {
      setBusy(null);
    }
  }

  async function runBatchNow() {
    if (busy) return;
    setBusy("run");
    setError("");
    setMessage("");
    try {
      const response = await fetch(`${API}/api/v1/admin/classification-decisions/run-now?batch_size=5`, {
        method: "POST",
        headers: { "X-Admin-Key": adminKey },
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) throw new Error(errorMessage(body, "立即仲裁失败"));
      setMessage(
        `已完成一批仲裁：处理 ${body.processed} 条，通过 ${body.resolved} 条，待人工 ${body.needs_manual} 条，更新报价 ${body.offers_updated} 条。`
      );
      setQueueReloadTick((prev) => prev + 1);
      await refreshSavedSummary();
    } catch (err) {
      setError(err instanceof Error ? err.message : "仲裁请求失败");
    } finally {
      setBusy(null);
    }
  }

  async function resolveDecision(item: ClassificationDecisionItem) {
    if (busyDecisionIds[item.id]) return;
    setBusyDecisionIds((prev) => ({ ...prev, [item.id]: true }));
    setError("");
    setMessage("");
    try {
      const targetSlug = draftSlugById[item.id] ?? "";
      const response = await fetch(`${API}/api/v1/admin/classification-decisions/${item.id}/resolve`, {
        method: "POST",
        headers: { "X-Admin-Key": adminKey, "Content-Type": "application/json" },
        body: JSON.stringify({
          product_slug: targetSlug,
          reason: "管理员在灰区复核队列人工确认并保存为同类模式",
        }),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) throw new Error(errorMessage(body, "人工确认失败"));
      setMessage(
        `模式已保存为 ${body.product_slug || "未归类/排除"}，并同步更新 ${body.propagated || 0} 条同类在售/待审报价。`
      );
      dirtyDraftIdsRef.current.delete(item.id);
      setQueueReloadTick((prev) => prev + 1);
      await refreshSavedSummary();
    } catch (err) {
      setError(err instanceof Error ? err.message : "人工确认请求失败");
    } finally {
      setBusyDecisionIds((prev) => {
        const next = { ...prev };
        delete next[item.id];
        return next;
      });
    }
  }

  async function retryDecision(item: ClassificationDecisionItem) {
    if (busyDecisionIds[item.id]) return;
    setBusyDecisionIds((prev) => ({ ...prev, [item.id]: true }));
    setError("");
    setMessage("");
    try {
      const response = await fetch(`${API}/api/v1/admin/classification-decisions/${item.id}/retry`, {
        method: "POST",
        headers: { "X-Admin-Key": adminKey },
      });
      if (!response.ok) throw new Error("重新入队失败");
      setMessage(`已将 #${item.id} 重新加入待仲裁队列。`);
      dirtyDraftIdsRef.current.delete(item.id);
      setQueueReloadTick((prev) => prev + 1);
      await refreshSavedSummary();
    } catch (err) {
      setError(err instanceof Error ? err.message : "重新入队失败");
    } finally {
      setBusyDecisionIds((prev) => {
        const next = { ...prev };
        delete next[item.id];
        return next;
      });
    }
  }

  return (
    <div className="border-t border-[color:var(--line-strong)] p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <h3 className="text-sm font-semibold text-[color:var(--ink)]">异步 LLM 分类仲裁（灰区缓存）</h3>
          {saved && (
            <span
              className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                saved.effective_source !== "disabled"
                  ? "bg-[color:var(--success-soft)] text-[color:var(--success)]"
                  : "bg-[color:var(--subtle)] text-[color:var(--muted)]"
              }`}
            >
              {effectiveSourceLabel(saved)}
            </span>
          )}
        </div>
        {saved && (
          <div className="flex flex-wrap items-center gap-2 text-xs text-[color:var(--muted)]">
            <span>待仲裁 <strong>{saved.pending_count}</strong></span>
            <span>·</span>
            <span>待人工 <strong>{saved.needs_manual_count}</strong></span>
            <span>·</span>
            <span>已缓存 <strong>{saved.resolved_count}</strong></span>
          </div>
        )}
      </div>

      <p className="mt-1.5 text-xs leading-5 text-[color:var(--muted)]">
        仅对命中灰区信号（多品牌、价格异常、语义冲突、仅详情含品牌、用户纠错等）的商品按内容指纹异步仲裁，相同商品只调一次并永久缓存复用。独立地址/密钥留空时自动回退复用上方「AI 价格助手」配置。
      </p>

      {loading && <p role="status" className="mt-4 text-sm text-[color:var(--muted)]">正在读取分类 AI 配置…</p>}

      {form && (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void submit("save");
          }}
          className="mt-4"
        >
          <fieldset disabled={loading || busy !== null}>
            <div className="flex flex-wrap gap-5">
              <label className="flex min-h-10 cursor-pointer items-center gap-2.5 text-sm font-medium">
                <input
                  type="checkbox"
                  checked={form.enabled}
                  onChange={(event) => change({ enabled: event.target.checked })}
                  className="h-4 w-4 accent-[color:var(--ink)]"
                />
                启用异步 LLM 分类仲裁
              </label>
              <label className="flex min-h-10 cursor-pointer items-center gap-2.5 text-sm font-medium">
                <input
                  type="checkbox"
                  checked={form.use_bot_ai_fallback}
                  onChange={(event) => change({ use_bot_ai_fallback: event.target.checked })}
                  className="h-4 w-4 accent-[color:var(--ink)]"
                />
                独立配置留空时自动复用「AI 价格助手」
                <span className="text-xs font-normal text-[color:var(--muted)]">
                  ({form.bot_ai_fallback_available ? "已检测到可用配置" : "上方尚未配置"})
                </span>
              </label>
            </div>

            <div className="mt-4 grid gap-4 md:grid-cols-2">
              <label className="text-sm font-medium">
                每日最大调用次数
                <input
                  type="number"
                  min={10}
                  max={5000}
                  value={form.daily_limit}
                  onChange={(event) => change({ daily_limit: Number(event.target.value) })}
                  className={inputClass}
                />
              </label>
              <label className="text-sm font-medium">
                自动放行置信度阈值 (%)
                <input
                  type="number"
                  min={70}
                  max={100}
                  value={form.min_auto_approve_confidence}
                  onChange={(event) => change({ min_auto_approve_confidence: Number(event.target.value) })}
                  className={inputClass}
                />
              </label>
              <label className="text-sm font-medium md:col-span-2">
                独立 API 接口地址（可选，留空则回退复用上方 AI 配置）
                <input
                  type="url"
                  value={form.base_url}
                  onChange={(event) => change({ base_url: event.target.value })}
                  maxLength={500}
                  placeholder="留空自动复用上方 AI 配置；或填写 https://api.example.com/v1"
                  autoComplete="off"
                  spellCheck={false}
                  className={inputClass}
                />
              </label>
              <label className="text-sm font-medium">
                独立模型名称（可选）
                <input
                  value={form.model}
                  onChange={(event) => change({ model: event.target.value })}
                  maxLength={150}
                  placeholder="例如 gpt-4o-mini / deepseek-chat"
                  autoComplete="off"
                  spellCheck={false}
                  className={inputClass}
                />
              </label>
              <label className="text-sm font-medium">
                接口格式
                <select
                  value={form.api_style}
                  onChange={(event) =>
                    change({ api_style: event.target.value as ClassificationAISettings["api_style"] })
                  }
                  className={inputClass}
                >
                  <option value="chat_completions">Chat Completions（兼容接口）</option>
                  <option value="responses">Responses</option>
                </select>
              </label>
              <label className="text-sm font-medium md:col-span-2">
                独立 API 密钥（可选）
                <input
                  type="password"
                  value={apiKey}
                  disabled={clearKey}
                  onChange={(event) => {
                    setApiKey(event.target.value);
                    setMessage("");
                    setError("");
                  }}
                  maxLength={4096}
                  placeholder={form.api_key_configured ? "已配置独立密钥，留空保留；填写新密钥可替换" : "留空则复用上方 AI 密钥"}
                  autoComplete="new-password"
                  spellCheck={false}
                  className={inputClass}
                />
              </label>
            </div>

            {form.api_key_configured && (
              <label className="mt-3 flex min-h-10 cursor-pointer items-center gap-2.5 text-xs text-[color:var(--muted)]">
                <input
                  type="checkbox"
                  checked={clearKey}
                  onChange={(event) => {
                    setClearKey(event.target.checked);
                    setApiKey("");
                    setMessage("");
                    setError("");
                  }}
                  className="h-4 w-4 accent-[color:var(--ink)]"
                />
                清除独立保存的密钥（清除并清空地址/模型后将回退复用现有 AI 配置）
              </label>
            )}

            <div className="mt-4 flex flex-wrap gap-3">
              <button
                type="submit"
                className="tactile min-h-10 rounded-[10px] bg-[color:var(--ink)] px-4 text-sm font-semibold text-[color:var(--panel)] hover:opacity-90 disabled:opacity-50"
              >
                {busy === "save" ? "正在保存…" : "保存配置"}
              </button>
              <button
                type="button"
                onClick={() => void submit("test")}
                className="tactile min-h-10 rounded-[10px] border border-[color:var(--line-strong)] px-4 text-sm font-medium hover:bg-[color:var(--subtle)] disabled:opacity-50"
              >
                {busy === "test" ? "正在测试…" : "测试分类仲裁"}
              </button>
              <button
                type="button"
                onClick={() => void runBatchNow()}
                className="tactile min-h-10 rounded-[10px] border border-[color:var(--line-strong)] px-4 text-sm font-medium hover:bg-[color:var(--subtle)] disabled:opacity-50"
              >
                {busy === "run" ? "正在仲裁…" : "立即仲裁 5 条待处理"}
              </button>
            </div>
          </fieldset>
        </form>
      )}

      {error && <p role="alert" className="mt-3 text-sm text-[color:var(--danger)]">{error}</p>}
      {message && <p role="status" className="mt-3 text-sm text-[color:var(--success)]">{message}</p>}

      {/* 灰区分类复核队列 */}
      <div className="mt-6 border-t border-[color:var(--line)] pt-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h4 className="text-sm font-semibold text-[color:var(--ink)]">
              灰区分类与内容指纹队列 <span className="font-normal text-[color:var(--muted)]">({queueTotal})</span>
            </h4>
            <p className="mt-0.5 text-xs text-[color:var(--muted)]">
              人工确认后将保存为永久内容指纹模式（manual_pattern），自动修正同平台同类商品并防止后续刷新回退。
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {(
              [
                ["needs_manual", "待人工复核"],
                ["pending", "待仲裁"],
                ["resolved", "已生效"],
                ["failed", "失败"],
                ["all", "全部"],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                onClick={() => {
                  setQueueStatus(key);
                  setQueueOffset(0);
                }}
                className={`rounded-full px-3 py-1 text-xs font-medium transition ${
                  queueStatus === key
                    ? "bg-[color:var(--ink)] text-[color:var(--panel)]"
                    : "border border-[color:var(--line-strong)] bg-[color:var(--panel)] text-[color:var(--ink)] hover:bg-[color:var(--subtle)]"
                }`}
              >
                {label}
              </button>
            ))}
            <input
              type="search"
              value={queueSearch}
              onChange={(event) => {
                setQueueSearch(event.target.value);
                setQueueOffset(0);
              }}
              placeholder="搜索标题 / slug…"
              className="h-8 rounded-[8px] border border-[color:var(--line-strong)] bg-[color:var(--surface)] px-2.5 text-xs"
            />
          </div>
        </div>

        <div className="mt-3 divide-y divide-[color:var(--line)] rounded-[12px] border border-[color:var(--line)] bg-[color:var(--surface)]">
          {queueLoading ? (
            <div className="p-6 text-center text-xs text-[color:var(--muted)]">正在加载灰区分类队列…</div>
          ) : queueError ? (
            <div role="alert" className="flex flex-wrap items-center justify-center gap-3 p-6 text-xs text-[color:var(--danger)]">
              <span>{queueError}</span>
              <button
                type="button"
                onClick={() => void loadDecisions()}
                className="rounded-[8px] border border-[color:var(--line-strong)] bg-[color:var(--panel)] px-2.5 py-1 text-xs text-[color:var(--ink)] hover:bg-[color:var(--subtle)]"
              >
                重试
              </button>
            </div>
          ) : decisions.length === 0 ? (
            <div className="p-6 text-center text-xs text-[color:var(--muted)]">当前筛选条件下暂无记录。</div>
          ) : (
            decisions.map((item) => (
              <div key={item.id} className="grid gap-3 p-4 lg:grid-cols-[1fr_280px] lg:items-center">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                    <span className="mono text-[color:var(--muted)]">#{item.id}</span>
                    {item.source_platform && (
                      <span className="rounded bg-[color:var(--subtle)] px-1.5 py-0.5 text-[color:var(--ink)]">
                        {item.source_platform}
                      </span>
                    )}
                    <span className="rounded bg-[color:var(--subtle)] px-1.5 py-0.5 font-medium">
                      {item.source_kind === "manual_pattern" ? "人工模式" : item.status}
                    </span>
                    {item.sample_price && (
                      <span className="mono font-medium text-[color:var(--ink)]">¥{item.sample_price}</span>
                    )}
                    {(item.review_reasons || []).map((reason) => (
                      <span
                        key={reason}
                        className="rounded bg-[color:var(--warning-soft)] px-1.5 py-0.5 text-[color:var(--warning)]"
                      >
                        {REASON_LABELS[reason] || reason}
                      </span>
                    ))}
                  </div>
                  <p className="mt-1.5 break-words text-sm font-medium text-[color:var(--ink)]">
                    {item.sample_title || "(无标题)"}
                  </p>
                  <p className="mt-0.5 text-xs text-[color:var(--muted)]">
                    原始分类：{item.sample_category || "无"} · 规则建议：{item.rule_slug || "未归类"}
                    {item.model_version ? ` · 模型判定(${item.model_version})：${item.product_slug || "未归类"} (${item.confidence}%)` : ""}
                  </p>
                  {item.reason && (
                    <p className="mt-1 text-xs text-[color:var(--muted)]">说明：{item.reason}</p>
                  )}
                  {item.last_error && (
                    <p className="mt-1 text-xs text-[color:var(--danger)]">最近错误：{item.last_error}</p>
                  )}
                </div>

                <div className="flex flex-col gap-2">
                  <select
                    value={draftSlugById[item.id] ?? ""}
                    onChange={(event) => {
                      dirtyDraftIdsRef.current.add(item.id);
                      setDraftSlugById((prev) => ({ ...prev, [item.id]: event.target.value }));
                    }}
                    className="w-full rounded-[8px] border border-[color:var(--line-strong)] bg-[color:var(--panel)] px-2.5 py-1.5 text-xs"
                  >
                    <option value="">未分类 / 排除</option>
                    {PRODUCT_CATEGORIES.map((brand) => (
                      <optgroup key={brand} label={brand}>
                        {PRODUCT_TABS[brand].map((p) => (
                          <option key={p.slug} value={p.slug}>
                            {p.label} ({p.slug})
                          </option>
                        ))}
                      </optgroup>
                    ))}
                  </select>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      disabled={Boolean(busyDecisionIds[item.id])}
                      onClick={() => void resolveDecision(item)}
                      className="flex-1 rounded-[8px] bg-[color:var(--ink)] px-3 py-1.5 text-xs font-medium text-[color:var(--panel)] hover:opacity-90 disabled:opacity-50"
                    >
                      保存为同类模式
                    </button>
                    <button
                      type="button"
                      disabled={Boolean(busyDecisionIds[item.id])}
                      onClick={() => void retryDecision(item)}
                      className="rounded-[8px] border border-[color:var(--line-strong)] px-2.5 py-1.5 text-xs hover:bg-[color:var(--subtle)] disabled:opacity-50"
                    >
                      重算
                    </button>
                  </div>
                </div>
              </div>
            ))
          )}
        </div>
        {queueTotal > QUEUE_PAGE_SIZE && (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs text-[color:var(--muted)]">
            <span>
              第 {Math.floor(queueOffset / QUEUE_PAGE_SIZE) + 1} / {Math.max(1, Math.ceil(queueTotal / QUEUE_PAGE_SIZE))} 页（共 {queueTotal} 条）
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={queueLoading || queueOffset <= 0}
                onClick={() => setQueueOffset((prev) => Math.max(0, prev - QUEUE_PAGE_SIZE))}
                className="rounded-[8px] border border-[color:var(--line-strong)] bg-[color:var(--panel)] px-3 py-1 text-xs text-[color:var(--ink)] hover:bg-[color:var(--subtle)] disabled:opacity-50"
              >
                上一页
              </button>
              <button
                type="button"
                disabled={queueLoading || queueOffset + QUEUE_PAGE_SIZE >= queueTotal}
                onClick={() => setQueueOffset((prev) => prev + QUEUE_PAGE_SIZE)}
                className="rounded-[8px] border border-[color:var(--line-strong)] bg-[color:var(--panel)] px-3 py-1 text-xs text-[color:var(--ink)] hover:bg-[color:var(--subtle)] disabled:opacity-50"
              >
                下一页
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
