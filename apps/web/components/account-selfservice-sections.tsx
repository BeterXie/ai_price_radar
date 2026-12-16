"use client";

import Link from "next/link";
import { useState } from "react";
import {
  ArrowSquareOut,
  CheckCircle,
  Key,
  PencilSimple,
  Plugs,
  Storefront,
  WarningCircle,
  X,
} from "@phosphor-icons/react";
import { RelayGroupFields, groupInputs, type RelayGroupDraft } from "@/components/relay-group-fields";
import { updateUserRelay, updateUserShop } from "@/lib/auth-client";
import { exactTime } from "@/lib/format";
import type { UserRelayItem, UserShopItem } from "@/lib/types";

const SHOP_STATUS_LABELS: Record<string, { label: string; tone: string }> = {
  published: { label: "已收录", tone: "bg-[color:var(--success-soft)] text-[color:var(--success)] border-[color:var(--success)]/30" },
  onboarded: { label: "已收录", tone: "bg-[color:var(--success-soft)] text-[color:var(--success)] border-[color:var(--success)]/30" },
  approved: { label: "已初审通过", tone: "bg-[color:var(--info-soft)] text-[color:var(--info)] border-[color:var(--line-strong)]" },
  syncing: { label: "同步中", tone: "bg-[color:var(--info-soft)] text-[color:var(--info)] border-[color:var(--line-strong)]" },
  pending_review: { label: "待审核", tone: "bg-[color:var(--warning-soft,#fef3c7)] text-[color:var(--warning,#b45309)] border-[color:var(--warning,#b45309)]/30" },
  submitted: { label: "已提交", tone: "bg-[color:var(--subtle)] text-[color:var(--muted)] border-[color:var(--line)]" },
  detecting: { label: "检测中", tone: "bg-[color:var(--subtle)] text-[color:var(--muted)] border-[color:var(--line)]" },
  rejected: { label: "已驳回", tone: "bg-[color:var(--danger-soft)] text-[color:var(--danger)] border-[color:var(--danger)]/30" },
  disabled: { label: "已停用", tone: "bg-[color:var(--danger-soft)] text-[color:var(--danger)] border-[color:var(--danger)]/30" },
  no_products: { label: "暂无可收录商品", tone: "bg-[color:var(--subtle)] text-[color:var(--muted)] border-[color:var(--line)]" },
};

const RELAY_HEALTH_LABELS: Record<string, string> = {
  healthy: "探活正常",
  degraded: "响应较慢",
  unhealthy: "探活异常",
  credential_error: "密钥异常",
  config_error: "配置异常",
  stale: "待更新",
  not_checked: "等待首次检测",
  disabled: "未开启检测",
};

function splitList(text: string): string[] {
  return Array.from(new Set(text.split(/[\n,，;；]+/).map((item) => item.trim()).filter(Boolean)));
}

function getRelayStatusMeta(relay: UserRelayItem): { label: string; tone: string } {
  if (relay.review_status === "rejected") {
    return {
      label: "已驳回",
      tone: "bg-[color:var(--danger-soft)] text-[color:var(--danger)] border-[color:var(--danger)]/30",
    };
  }
  if (relay.review_status === "pending") {
    return {
      label: "待审核",
      tone: "bg-[color:var(--warning-soft,#fef3c7)] text-[color:var(--warning,#b45309)] border-[color:var(--warning,#b45309)]/30",
    };
  }
  if (relay.is_enabled) {
    return {
      label: "已上线",
      tone: "bg-[color:var(--success-soft)] text-[color:var(--success)] border-[color:var(--success)]/30",
    };
  }
  return {
    label: "未展示",
    tone: "bg-[color:var(--subtle)] text-[color:var(--muted)] border-[color:var(--line)]",
  };
}

function ShopSelfServiceCard({
  shop,
  onUpdated,
}: {
  shop: UserShopItem;
  onUpdated: (next: UserShopItem) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [baseline, setBaseline] = useState<UserShopItem>(shop);
  const [name, setName] = useState(shop.shop_name);
  const [description, setDescription] = useState(shop.description);
  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState<{ type: "success" | "error"; text: string } | null>(null);

  const badge = SHOP_STATUS_LABELS[shop.status] || SHOP_STATUS_LABELS[shop.workflow_status] || {
    label: shop.status,
    tone: "bg-[color:var(--subtle)] text-[color:var(--muted)] border-[color:var(--line)]",
  };

  const handleOpenEdit = () => {
    setBaseline(shop);
    setName(shop.shop_name);
    setDescription(shop.description);
    setFeedback(null);
    setEditing(true);
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    const cleanName = name.trim();
    const cleanDescription = description.trim();
    if (!cleanName) {
      setFeedback({ type: "error", text: "请填写店铺名称" });
      return;
    }
    const patch: Parameters<typeof updateUserShop>[1] = {};
    if (cleanName !== baseline.shop_name) patch.shop_name = cleanName;
    if (cleanDescription !== baseline.description) patch.description = cleanDescription;
    if (Object.keys(patch).length === 0) {
      setEditing(false);
      setFeedback({ type: "success", text: "资料未发生变更" });
      return;
    }
    setSaving(true);
    setFeedback(null);
    try {
      const updated = await updateUserShop(shop.intake_id, patch);
      onUpdated(updated);
      setEditing(false);
      setFeedback({ type: "success", text: "店铺名称与公开简介已保存" });
    } catch (err) {
      const message = err instanceof Error ? err.message : "";
      setFeedback({
        type: "error",
        text: !message || message.startsWith("Request failed")
          ? "店铺资料未能保存，编辑内容已保留。请稍后重试。"
          : message,
      });
    } finally {
      setSaving(false);
    }
  };

  return (
    <article className="rounded-xl border border-[color:var(--line)] bg-[color:var(--paper)] p-4 space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h4 className="text-sm font-bold text-[color:var(--ink)]">
              {shop.shop_name || "未命名店铺"}
            </h4>
            <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium ${badge.tone}`}>
              {badge.label}
            </span>
            <span className="rounded bg-[color:var(--subtle)] px-2 py-0.5 text-[11px] text-[color:var(--muted)]">
              {shop.source_platform_label}
            </span>
          </div>
          <p className="mono break-all text-xs text-[color:var(--muted)]">{shop.shop_url || shop.source_url}</p>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-[color:var(--muted)]">
            {shop.is_shop_linked ? (
              <>
                <span>在售报价：{shop.offer_count} 条</span>
                <span>累计点击：{shop.total_clicks} 次</span>
                {shop.last_success_at && <span>最近成功采集 {exactTime(shop.last_success_at)}</span>}
                {shop.shop_token ? (
                  <Link
                    href={`/shops/${encodeURIComponent(shop.shop_token)}`}
                    className="inline-flex items-center gap-1 font-medium text-[color:var(--ink)] hover:underline"
                  >
                    查看店铺主页 <ArrowSquareOut size={12} />
                  </Link>
                ) : null}
              </>
            ) : (
              <span>申请编号：#{shop.intake_id}</span>
            )}
          </div>
        </div>

        {shop.can_edit && !editing ? (
          <button
            type="button"
            onClick={handleOpenEdit}
            className="button-secondary !px-3 text-sm inline-flex items-center gap-1.5"
          >
            <PencilSimple size={14} /> 编辑名称与简介
          </button>
        ) : null}
      </div>

      {shop.description && !editing ? (
        <p className="rounded-lg border border-[color:var(--line)] bg-[color:var(--subtle)] px-3 py-2 text-xs leading-5 text-[color:var(--ink)]">
          {shop.description}
        </p>
      ) : null}

      {shop.decision_note ? (
        <p className="text-xs text-[color:var(--muted)]">审核备注：{shop.decision_note}</p>
      ) : null}
      {shop.failure_reason ? (
        <p className="text-xs text-[color:var(--danger)]">检测说明：{shop.failure_reason}</p>
      ) : null}

      {feedback && (
        <div
          role={feedback.type === "error" ? "alert" : "status"}
          className={`flex items-center gap-2 rounded-lg border px-3 py-2 text-xs ${
            feedback.type === "success"
              ? "border-[color:var(--success)]/30 bg-[color:var(--success-soft)] text-[color:var(--success)]"
              : "border-[color:var(--danger)]/30 bg-[color:var(--danger-soft)] text-[color:var(--danger)]"
          }`}
        >
          {feedback.type === "success" ? <CheckCircle size={15} weight="fill" /> : <WarningCircle size={15} weight="fill" />}
          <span>{feedback.text}</span>
        </div>
      )}

      {editing && (
        <form onSubmit={handleSubmit} className="space-y-3 border-t border-[color:var(--line)] pt-3">
          <fieldset disabled={saving} className="space-y-3">
            <label className="grid gap-1 text-xs font-medium text-[color:var(--muted)]">
              <span>店铺名称（必填）</span>
              <input
                type="text"
                required
                maxLength={120}
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="field text-sm"
              />
            </label>
            <label className="grid gap-1 text-xs font-medium text-[color:var(--muted)]">
              <span>公开简介（展示在店铺详情页顶部，最多 1000 字）</span>
              <textarea
                rows={3}
                maxLength={1000}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="介绍主营品类、发货方式、客服联系时间或质保说明等"
                className="field resize-y text-sm"
              />
            </label>
          </fieldset>
          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              disabled={saving}
              onClick={() => setEditing(false)}
              className="button-secondary !px-3 text-sm disabled:opacity-50"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={saving}
              className="button-primary !px-4 text-sm disabled:opacity-50"
            >
              {saving ? "保存中…" : "保存修改"}
            </button>
          </div>
        </form>
      )}
    </article>
  );
}

function canonicalBaseUrl(raw: string): string {
  const cleaned = raw.trim();
  if (!cleaned) return "";
  try {
    const parsed = new URL(cleaned);
    return `${parsed.origin}${parsed.pathname}`.replace(/\/+$/, "");
  } catch {
    return cleaned.replace(/\/+$/, "");
  }
}

function RelaySelfServiceCard({
  relay,
  onUpdated,
}: {
  relay: UserRelayItem;
  onUpdated: (next: UserRelayItem) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [baseline, setBaseline] = useState<UserRelayItem>(relay);
  const [name, setName] = useState(relay.name);
  const [tagline, setTagline] = useState(relay.tagline);
  const [description, setDescription] = useState(relay.description);
  const [priceNote, setPriceNote] = useState(relay.price_note);
  const [billingNote, setBillingNote] = useState(relay.billing_note);
  const [modelsText, setModelsText] = useState(relay.supported_models.join(", "));
  const [tagsText, setTagsText] = useState(relay.tags.join(", "));
  const [groups, setGroups] = useState<RelayGroupDraft[]>(relay.groups || []);
  const [groupsDirty, setGroupsDirty] = useState(false);
  const [baseUrl, setBaseUrl] = useState(relay.base_url);
  const [apiKey, setApiKey] = useState("");
  const [probeProtocol, setProbeProtocol] = useState<"openai" | "anthropic" | "gemini">(relay.probe_protocol || "openai");
  const [probeModel, setProbeModel] = useState(relay.probe_model);
  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState<{ type: "success" | "error"; text: string } | null>(null);

  const openEditor = () => {
    setBaseline(relay);
    setName(relay.name);
    setTagline(relay.tagline);
    setDescription(relay.description);
    setPriceNote(relay.price_note);
    setBillingNote(relay.billing_note);
    setModelsText(relay.supported_models.join(", "));
    setTagsText(relay.tags.join(", "));
    setGroups(relay.groups || []);
    setGroupsDirty(false);
    setBaseUrl(relay.base_url);
    setApiKey("");
    setProbeProtocol(relay.probe_protocol || "openai");
    setProbeModel(relay.probe_model);
    setFeedback(null);
    setEditing(true);
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setSaving(true);
    setFeedback(null);
    try {
      const patch: Parameters<typeof updateUserRelay>[1] = {};
      const nextName = name.trim();
      const nextTagline = tagline.trim();
      const nextDescription = description.trim();
      const nextPriceNote = priceNote.trim();
      const nextBillingNote = billingNote.trim();
      const nextModels = splitList(modelsText);
      const nextTags = splitList(tagsText);
      const nextBaseUrl = baseUrl.trim();
      const nextProbeModel = probeModel.trim();
      const nextApiKey = apiKey.trim();

      const baseUrlEdited = nextBaseUrl !== baseline.base_url;
      const baseUrlChanged =
        baseUrlEdited &&
        relay.has_api_key &&
        (canonicalBaseUrl(nextBaseUrl) !== canonicalBaseUrl(baseline.base_url) ||
          canonicalBaseUrl(nextBaseUrl) !== canonicalBaseUrl(relay.base_url));
      if (baseUrlChanged && !nextApiKey) {
        setFeedback({
          type: "error",
          text: "修改 Base URL 时必须同时重新填写检测 API 密钥，避免将既有密钥发送至新地址",
        });
        setSaving(false);
        return;
      }

      if (nextName !== baseline.name) patch.name = nextName;
      if (nextTagline !== baseline.tagline) patch.tagline = nextTagline;
      if (nextDescription !== baseline.description) patch.description = nextDescription;
      if (nextPriceNote !== baseline.price_note) patch.price_note = nextPriceNote;
      if (nextBillingNote !== baseline.billing_note) patch.billing_note = nextBillingNote;
      if (nextModels.join("\n") !== baseline.supported_models.join("\n")) patch.supported_models = nextModels;
      if (nextTags.join("\n") !== baseline.tags.join("\n")) patch.tags = nextTags;
      if (groupsDirty) patch.groups = groupInputs(groups);
      if (baseUrlEdited) patch.base_url = nextBaseUrl;
      if (probeProtocol !== (baseline.probe_protocol || "openai")) patch.probe_protocol = probeProtocol;
      if (nextProbeModel !== baseline.probe_model) patch.probe_model = nextProbeModel;
      if (nextApiKey) patch.api_key = nextApiKey;

      if (Object.keys(patch).length === 0) {
        setEditing(false);
        setFeedback({ type: "success", text: "资料未发生变更" });
        setSaving(false);
        return;
      }

      const updated = await updateUserRelay(relay.id, patch);
      onUpdated(updated);
      setApiKey("");
      setGroupsDirty(false);
      setEditing(false);
      setFeedback({
        type: "success",
        text: nextApiKey
          ? "中转站资料与检测密钥已更新，下一次巡检将使用新密钥重新检测"
          : "中转站资料已保存",
      });
    } catch (err) {
      setFeedback({ type: "error", text: err instanceof Error ? err.message : "保存失败，请检查输入项" });
    } finally {
      setSaving(false);
    }
  };

  const { label: statusText, tone: statusTone } = getRelayStatusMeta(relay);
  const requiresApiKeyForBaseUrlChange =
    relay.has_api_key &&
    baseUrl.trim() !== baseline.base_url &&
    (canonicalBaseUrl(baseUrl) !== canonicalBaseUrl(baseline.base_url) ||
      canonicalBaseUrl(baseUrl) !== canonicalBaseUrl(relay.base_url));
  let apiKeyPlaceholder = "输入专门用于稳定性检测的低额度密钥";
  if (requiresApiKeyForBaseUrlChange) {
    apiKeyPlaceholder = "修改 Base URL 后必须重新输入检测密钥";
  } else if (relay.has_api_key) {
    apiKeyPlaceholder = "已加密保存；留空保持不变，输入新密钥可替换";
  }

  const healthStatus = relay.health?.status ? (RELAY_HEALTH_LABELS[relay.health.status] || relay.health.status) : "未检测";

  return (
    <article className="rounded-xl border border-[color:var(--line)] bg-[color:var(--paper)] p-4 space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h4 className="text-sm font-bold text-[color:var(--ink)]">{relay.name}</h4>
            <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium ${statusTone}`}>
              {statusText}
            </span>
            <span className="inline-flex items-center gap-1 rounded bg-[color:var(--subtle)] px-2 py-0.5 text-[11px] text-[color:var(--muted)]">
              <Key size={11} />
              {relay.has_api_key ? "检测密钥已加密保存" : "未配置检测密钥"}
            </span>
            <span className="rounded bg-[color:var(--subtle)] px-2 py-0.5 text-[11px] text-[color:var(--muted)]">
              {healthStatus}
            </span>
          </div>
          {relay.url ? <p className="mono break-all text-xs text-[color:var(--muted)]">{relay.url}</p> : null}
          {relay.tagline ? <p className="text-xs text-[color:var(--ink)]">{relay.tagline}</p> : null}
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-[color:var(--muted)]">
            {relay.price_note ? <span>报价：{relay.price_note}</span> : null}
            {relay.billing_note ? <span>计费：{relay.billing_note}</span> : null}
            {relay.probe_model ? <span className="mono">检测模型：{relay.probe_model}</span> : null}
            <span>点击：{relay.click_count} 次</span>
          </div>
        </div>

        {relay.review_status !== "rejected" && !editing ? (
          <button
            type="button"
            onClick={openEditor}
            className="button-secondary !min-h-8 !px-3 text-xs inline-flex items-center gap-1.5"
          >
            <PencilSimple size={14} /> 编辑密钥与资料
          </button>
        ) : null}
      </div>

      {relay.description && !editing ? (
        <p className="rounded-lg border border-[color:var(--line)] bg-[color:var(--subtle)] px-3 py-2 text-xs leading-5 text-[color:var(--ink)]">
          {relay.description}
        </p>
      ) : null}

      {feedback && (
        <div
          role={feedback.type === "error" ? "alert" : "status"}
          className={`flex items-center gap-2 rounded-lg border px-3 py-2 text-xs ${
            feedback.type === "success"
              ? "border-[color:var(--success)]/30 bg-[color:var(--success-soft)] text-[color:var(--success)]"
              : "border-[color:var(--danger)]/30 bg-[color:var(--danger-soft)] text-[color:var(--danger)]"
          }`}
        >
          {feedback.type === "success" ? <CheckCircle size={15} weight="fill" /> : <WarningCircle size={15} weight="fill" />}
          <span>{feedback.text}</span>
        </div>
      )}

      {editing && (
        <form onSubmit={handleSubmit} className="space-y-4 border-t border-[color:var(--line)] pt-4">
          <fieldset disabled={saving} className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="grid gap-1 text-xs font-medium text-[color:var(--muted)] sm:col-span-2">
              <span>中转站名称（必填）</span>
              <input
                type="text"
                required
                maxLength={100}
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="field text-sm"
              />
            </label>
            <label className="grid gap-1 text-xs font-medium text-[color:var(--muted)] sm:col-span-2">
              <span>一句话简介</span>
              <input
                type="text"
                maxLength={160}
                value={tagline}
                onChange={(e) => setTagline(e.target.value)}
                className="field text-sm"
              />
            </label>
            <label className="grid gap-1 text-xs font-medium text-[color:var(--muted)] sm:col-span-2">
              <span>详细描述</span>
              <textarea
                rows={3}
                maxLength={2000}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                className="field resize-y text-sm"
              />
            </label>
            <label className="grid gap-1 text-xs font-medium text-[color:var(--muted)]">
              <span>报价说明</span>
              <input
                type="text"
                maxLength={200}
                value={priceNote}
                onChange={(e) => setPriceNote(e.target.value)}
                className="field text-sm"
              />
            </label>
            <label className="grid gap-1 text-xs font-medium text-[color:var(--muted)]">
              <span>计费方式</span>
              <input
                type="text"
                maxLength={120}
                value={billingNote}
                onChange={(e) => setBillingNote(e.target.value)}
                className="field text-sm"
              />
            </label>
            <label className="grid gap-1 text-xs font-medium text-[color:var(--muted)] sm:col-span-2">
              <span>特性标签（逗号分隔，最多 12 个）</span>
              <input
                type="text"
                value={tagsText}
                onChange={(e) => setTagsText(e.target.value)}
                className="field text-sm"
              />
            </label>
            <label className="grid gap-1 text-xs font-medium text-[color:var(--muted)] sm:col-span-2">
              <span>支持模型（逗号或换行分隔，最多 40 个）</span>
              <textarea
                rows={2}
                value={modelsText}
                onChange={(e) => setModelsText(e.target.value)}
                className="field mono resize-y text-xs"
              />
            </label>
          </div>

          <fieldset className="grid gap-3 rounded-[10px] border border-[color:var(--line)] p-3.5 sm:grid-cols-2">
            <legend className="px-1.5 text-xs font-semibold text-[color:var(--ink)]">检测密钥与探活配置</legend>
            <label className="grid gap-1 text-xs text-[color:var(--muted)] sm:col-span-2">
              <span>Base URL</span>
              <input
                type="url"
                maxLength={1000}
                value={baseUrl}
                onChange={(e) => setBaseUrl(e.target.value)}
                placeholder="https://api.example.com/v1"
                className="field mono text-sm"
              />
            </label>
            <label className="grid gap-1 text-xs text-[color:var(--muted)] sm:col-span-2">
              <span>检测 API 密钥{requiresApiKeyForBaseUrlChange ? "（变更 Base URL 需重填）" : ""}</span>
              <input
                type="password"
                autoComplete="new-password"
                required={requiresApiKeyForBaseUrlChange}
                maxLength={1000}
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder={apiKeyPlaceholder}
                className="field mono text-sm"
              />
            </label>
            <label className="grid gap-1 text-xs text-[color:var(--muted)]">
              <span>接口协议</span>
              <select
                value={probeProtocol}
                onChange={(e) => setProbeProtocol(e.target.value as "openai" | "anthropic" | "gemini")}
                className="field text-sm"
              >
                <option value="openai">OpenAI 兼容接口</option>
                <option value="anthropic">Anthropic Messages</option>
                <option value="gemini">Gemini 原生接口</option>
              </select>
            </label>
            <label className="grid gap-1 text-xs text-[color:var(--muted)]">
              <span>检测模型 ID</span>
              <input
                type="text"
                maxLength={120}
                value={probeModel}
                onChange={(e) => setProbeModel(e.target.value)}
                className="field mono text-sm"
              />
            </label>
          </fieldset>

          <details className="rounded-[10px] border border-[color:var(--line)] p-3.5">
            <summary className="cursor-pointer text-xs font-semibold text-[color:var(--ink)]">
              分组与倍率设置（{groups.length} 组）
            </summary>
            <div className="mt-3">
              <RelayGroupFields
                groups={groups}
                onChange={(nextGroups) => {
                  setGroups(nextGroups);
                  setGroupsDirty(true);
                }}
              />
            </div>
          </details>
          </fieldset>

          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              disabled={saving}
              onClick={() => setEditing(false)}
              className="button-secondary !min-h-8 !px-3 text-xs inline-flex items-center gap-1 disabled:opacity-50"
            >
              <X size={13} /> 取消
            </button>
            <button
              type="submit"
              disabled={saving}
              className="button-primary !min-h-8 !px-4 text-xs disabled:opacity-50"
            >
              {saving ? "保存中…" : "保存修改"}
            </button>
          </div>
        </form>
      )}
    </article>
  );
}

export function AccountSelfServiceSections({
  shops,
  relays,
  loading,
  error,
  onRetry,
  onShopUpdated,
  onRelayUpdated,
}: {
  shops: UserShopItem[];
  relays: UserRelayItem[];
  loading: boolean;
  error?: string | null;
  onRetry?: () => void;
  onShopUpdated: (next: UserShopItem) => void;
  onRelayUpdated: (next: UserRelayItem) => void;
}) {
  if (loading && shops.length === 0 && relays.length === 0 && !error) return null;

  if (error && shops.length === 0 && relays.length === 0) {
    return (
      <section className="surface-panel p-5 sm:p-6 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 shadow-sm border border-[color:var(--danger)]/30">
        <div className="flex items-center gap-3 text-[color:var(--danger)]">
          <WarningCircle size={20} weight="fill" className="shrink-0" />
          <div>
            <h3 className="text-sm font-bold">我的店铺与中转站加载失败</h3>
            <p className="mt-0.5 text-xs opacity-90">{error}</p>
          </div>
        </div>
        {onRetry ? (
          <button type="button" disabled={loading} onClick={onRetry} className="button-secondary !min-h-8 !px-3.5 text-xs shrink-0 disabled:opacity-50">
            {loading ? "加载中…" : "重新加载"}
          </button>
        ) : null}
      </section>
    );
  }

  if (shops.length === 0 && relays.length === 0) {
    return (
      <section className="surface-panel p-5 sm:p-6 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 shadow-sm">
        <div className="flex items-center gap-3">
          <div className="grid h-10 w-10 shrink-0 place-items-center rounded-lg bg-[color:var(--subtle)] text-[color:var(--ink)]">
            <Storefront size={18} />
          </div>
          <div>
            <h3 className="text-sm font-bold text-[color:var(--ink)]">我的店铺与中转站</h3>
            <p className="mt-0.5 text-xs text-[color:var(--muted)]">
              使用收录申请时填写的同一邮箱登录后，将自动显示你提交的店铺与中转站并支持自助更新资料或密钥。
            </p>
          </div>
        </div>
        <Link href="/shops/submit" className="button-secondary tactile shrink-0 px-4 py-2 rounded-xl text-xs font-semibold">
          申请收录 →
        </Link>
      </section>
    );
  }

  return (
    <>
      {error ? (
        <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[color:var(--danger)]/30 bg-[color:var(--danger-soft)] px-4 py-3 text-xs text-[color:var(--danger)]">
          <span className="flex items-center gap-2"><WarningCircle size={15} weight="fill" />{error}</span>
          {onRetry ? <button type="button" disabled={loading} onClick={onRetry} className="underline underline-offset-4 font-semibold disabled:opacity-50">{loading ? "加载中…" : "重试"}</button> : null}
        </div>
      ) : null}
      {shops.length > 0 && (
        <section id="account-shops" className="surface-panel p-6 sm:p-8 shadow-sm space-y-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="flex items-start gap-3">
              <div className="grid h-10 w-10 shrink-0 place-items-center rounded-lg bg-[color:var(--subtle)] text-[color:var(--ink)]">
                <Storefront size={18} weight="fill" />
              </div>
              <div>
                <h3 className="text-lg font-bold text-[color:var(--ink)]">我的店铺（{shops.length}）</h3>
                <p className="mt-1 text-xs sm:text-sm text-[color:var(--muted)]">
                  查看收录进度，并自助修改店铺显示名称与公开简介。
                </p>
              </div>
            </div>
            <Link href="/shops/submit" className="button-secondary !min-h-8 !px-3 text-xs">
              提交新店铺
            </Link>
          </div>
          <div className="space-y-3">
            {shops.map((shop) => (
              <ShopSelfServiceCard key={shop.intake_id} shop={shop} onUpdated={onShopUpdated} />
            ))}
          </div>
        </section>
      )}

      {relays.length > 0 && (
        <section id="account-relays" className="surface-panel p-6 sm:p-8 shadow-sm space-y-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="flex items-start gap-3">
              <div className="grid h-10 w-10 shrink-0 place-items-center rounded-lg bg-[color:var(--subtle)] text-[color:var(--ink)]">
                <Plugs size={18} weight="fill" />
              </div>
              <div>
                <h3 className="text-lg font-bold text-[color:var(--ink)]">我的中转站（{relays.length}）</h3>
                <p className="mt-1 text-xs sm:text-sm text-[color:var(--muted)]">
                  自助更新检测 API 密钥、公开简介、报价计费与分组倍率。
                </p>
              </div>
            </div>
            <Link href="/relays" className="button-secondary !min-h-8 !px-3 text-xs">
              查看中转站广场
            </Link>
          </div>
          <div className="space-y-3">
            {relays.map((relay) => (
              <RelaySelfServiceCard key={relay.id} relay={relay} onUpdated={onRelayUpdated} />
            ))}
          </div>
        </section>
      )}
    </>
  );
}
