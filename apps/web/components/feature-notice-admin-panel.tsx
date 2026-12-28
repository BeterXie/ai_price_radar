"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { FeatureNoticeContent } from "@/components/feature-notice-content";
import type { FeatureNotice, FeatureNoticeInput } from "@/lib/feature-notice";

export function FeatureNoticeAdminPanel({ adminKey }: { adminKey: string }) {
  const [draft, setDraft] = useState<FeatureNoticeInput | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const request = useCallback(async (body?: FeatureNoticeInput) => {
    const response = await fetch("/api/v1/admin/feature-notice", {
      method: body ? "PUT" : "GET", cache: "no-store",
      headers: { "X-Admin-Key": adminKey, "Content-Type": "application/json" },
      ...(body ? { body: JSON.stringify(body) } : {}),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "保存失败，请检查标题、说明和链接格式");
    const { revision: _revision, ...input } = data as FeatureNotice;
    return input;
  }, [adminKey]);
  const load = useCallback(async () => {
    setBusy(true); setError("");
    try { setDraft(await request()); } catch (err) { setError(err instanceof Error ? err.message : "读取失败"); }
    finally { setBusy(false); }
  }, [request]);
  useEffect(() => { void load(); }, [load]);
  const save = async (event: FormEvent) => {
    event.preventDefault();
    if (!draft) return;
    setBusy(true); setError(""); setStatus("");
    try {
      const result = await request(draft);
      setDraft(result); setStatus(result.enabled ? "已保存并开启" : "已保存，消息已关闭");
    } catch (err) { setError(err instanceof Error ? err.message : "保存失败"); }
    finally { setBusy(false); }
  };
  const change = <K extends keyof FeatureNoticeInput>(key: K, value: FeatureNoticeInput[K]) => {
    setDraft(previous => previous ? { ...previous, [key]: value } : previous); setStatus("");
  };
  return <section className="data-table-frame p-5" aria-labelledby="feature-notice-admin-title">
    <h2 id="feature-notice-admin-title" className="text-base font-semibold">自动弹窗消息</h2>
    <p className="mt-1 text-sm text-[color:var(--muted)]">停留 30 秒后显示；同一消息关闭后不再提示，更新内容后重新提示。</p>
    {error && <p role="alert" className="mt-3 text-[color:var(--danger)]">{error}</p>}
    {status && <p role="status" className="mt-3">{status}</p>}
    {!draft ? <button type="button" className="button-secondary mt-4" disabled={busy} onClick={() => void load()}>{busy ? "正在读取…" : "重新读取"}</button> :
      <form onSubmit={save} className="mt-5 grid gap-6 lg:grid-cols-2">
        <fieldset disabled={busy} className="grid min-w-0 gap-4">
          <label className="flex items-center gap-2"><input type="checkbox" role="switch" checked={draft.enabled} onChange={event => change("enabled", event.target.checked)} />启用自动弹窗消息</label>
          <label>栏目文字<input className="field mt-1" maxLength={30} value={draft.badge} onChange={event => change("badge", event.target.value)} /></label>
          <label>标题<input className="field mt-1" required={draft.enabled} maxLength={80} value={draft.title} onChange={event => change("title", event.target.value)} /></label>
          <label>正文<textarea className="field mt-1" rows={3} maxLength={600} value={draft.content} onChange={event => change("content", event.target.value)} /></label>
          <div className="grid gap-3">
            {draft.highlights.map((item, index) => <fieldset key={index} className="grid gap-2 rounded-xl border hairline p-3">
              <legend>要点 {index + 1}</legend>
              <input className="field" aria-label={`要点 ${index + 1} 标题`} required maxLength={60} value={item.title} onChange={event => change("highlights", draft.highlights.map((row, i) => i === index ? { ...row, title: event.target.value } : row))} />
              <textarea className="field" aria-label={`要点 ${index + 1} 说明`} maxLength={300} value={item.content} onChange={event => change("highlights", draft.highlights.map((row, i) => i === index ? { ...row, content: event.target.value } : row))} />
              <button type="button" className="text-sm justify-self-end" onClick={() => change("highlights", draft.highlights.filter((_, i) => i !== index))}>移除要点 {index + 1}</button>
            </fieldset>)}
            {draft.highlights.length < 2 && <button type="button" className="button-secondary" onClick={() => change("highlights", [...draft.highlights, { title: "", content: "" }])}>添加要点</button>}
          </div>
          <div className="grid gap-3">
            {draft.actions.map((item, index) => <fieldset key={index} className="grid gap-2 rounded-xl border hairline p-3">
              <legend>{index === 0 ? "主要按钮" : "次要按钮"}</legend>
              <input className="field" aria-label={`按钮 ${index + 1} 文字`} required maxLength={30} value={item.label} onChange={event => change("actions", draft.actions.map((row, i) => i === index ? { ...row, label: event.target.value } : row))} />
              <input className="field" aria-label={`按钮 ${index + 1} 地址`} required maxLength={1000} placeholder="/relays 或 https://…" value={item.url} onChange={event => change("actions", draft.actions.map((row, i) => i === index ? { ...row, url: event.target.value } : row))} />
              <button type="button" className="text-sm justify-self-end" onClick={() => change("actions", draft.actions.filter((_, i) => i !== index))}>移除按钮 {index + 1}</button>
            </fieldset>)}
            {draft.actions.length < 2 && <button type="button" className="button-secondary" onClick={() => change("actions", [...draft.actions, { label: "", url: "" }])}>添加按钮</button>}
          </div>
          <button type="submit" className="button-primary">{busy ? "正在保存…" : "保存消息"}</button>
        </fieldset>
        <div className="self-start min-w-0 rounded-[26px] border hairline bg-[color:var(--subtle)] p-5">
          <p className="mb-5 text-xs text-[color:var(--muted)]">预览</p>
          <FeatureNoticeContent notice={draft} preview titleId="feature-preview-title" />
        </div>
      </form>}
  </section>;
}
