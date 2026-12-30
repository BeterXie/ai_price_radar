"use client";

import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { ArrowDown, ArrowUp, ArrowClockwise, Plus, Trash } from "@phosphor-icons/react";
import { HomeBanner } from "@/components/home-banner";
import { HomeBannerMotionEditor } from "@/components/home-banner-motion-editor";
import { BANNER_KINDS, BANNER_NAVIGATION, MAX_HOME_BANNERS, bannerDraft, bannerStatus, emptyBanner, localDateTime, utcDateTime } from "@/lib/home-banner";
import type { HomeBannerContent, HomeBannerContentPage, HomeBannerAdmin, HomeBannerAdminList, HomeBannerInput, HomeBannerMotion, HomeBannerSettings } from "@/lib/types";

function errorMessage(value: unknown, fallback: string): string {
  if (!value || typeof value !== "object" || !("detail" in value)) return fallback;
  const detail = (value as { detail: unknown }).detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map(item => item.msg || "字段无效").join("；");
  return fallback;
}

const shorten = (value: string, max: number) => Array.from(value).slice(0, max).join("");

export function HomeBannerAdminPanel({ apiBase, headers, adsEnabled }: { apiBase: string; headers: Record<string, string>; adsEnabled: boolean }) {
  const headerKey = JSON.stringify(headers);
  const stableHeaders = useMemo<Record<string, string>>(() => ({ ...JSON.parse(headerKey), "Content-Type": "application/json" }), [headerKey]);
  const [data, setData] = useState<HomeBannerAdminList | null>(null);
  const [motionDraft, setMotionDraft] = useState<HomeBannerMotion | null>(null);
  const [draft, setDraft] = useState<HomeBannerInput | null>(null);
  const [baseline, setBaseline] = useState("");
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [device, setDevice] = useState<"desktop" | "mobile">("desktop");
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<HomeBannerContent[]>([]);
  const [searching, setSearching] = useState(false);
  const [searchMessage, setSearchMessage] = useState("");
  const [timezone, setTimezone] = useState("");
  const dirty = draft !== null && JSON.stringify(draft) !== baseline;
  const motionDirty = motionDraft !== null && JSON.stringify(motionDraft) !== JSON.stringify(data?.motion);

  const request = useCallback(async <T,>(path: string, options: RequestInit = {}): Promise<T> => {
    const res = await fetch(`${apiBase}/api/v1/admin/${path}`, { ...options, headers: stableHeaders, credentials: "include", cache: "no-store" });
    if (!res.ok) throw new Error(errorMessage(await res.json().catch(() => null), `请求失败 (${res.status})`));
    return (res.status === 204 ? undefined : await res.json()) as T;
  }, [apiBase, stableHeaders]);

  const edit = (item: HomeBannerAdmin | null) => {
    if (dirty && !window.confirm("放弃当前尚未保存的更改？")) return;
    const next = item ? bannerDraft(item) : emptyBanner();
    setSelectedId(item?.id ?? null);
    setDraft(next);
    setBaseline(JSON.stringify(next));
    setResults([]);
    setQuery("");
    setSearchMessage("");
    setError("");
    setMessage("");
  };

  const load = useCallback(async (selection: "first" | number | null = "first") => {
    setBusy(true);
    setError("");
    try {
      const next = await request<HomeBannerAdminList>("home-banners");
      setData(next);
      setMotionDraft(null);
      const selected = selection === "first" ? next.items[0] : next.items.find(item => item.id === selection);
      const refreshed = selected ? bannerDraft(selected) : null;
      setSelectedId(selected?.id ?? null);
      setDraft(refreshed);
      setBaseline(refreshed ? JSON.stringify(refreshed) : "");
      setResults([]); setQuery(""); setSearchMessage(""); setMessage("");
    }
    catch (e) { setError(e instanceof Error ? e.message : "读取首页轮播失败"); }
    finally { setBusy(false); }
  }, [request]);

  const refresh = () => {
    if ((dirty || motionDirty) && !window.confirm("放弃尚未保存的更改并刷新？")) return;
    void load(selectedId);
  };

  useEffect(() => { void load(); setTimezone(Intl.DateTimeFormat().resolvedOptions().timeZone); }, [load]);
  useEffect(() => {
    if (!dirty && !motionDirty) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ""; };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty, motionDirty]);

  const updateSetting = async (values: { enabled?: boolean; autoplay?: boolean; motion?: Partial<HomeBannerMotion> }) => {
    setBusy(true); setError(""); setMessage("");
    try {
      const settings = await request<HomeBannerSettings>("home-banners/settings", { method: "PATCH", body: JSON.stringify(values) });
      setData(previous => previous ? { ...previous, ...settings } : previous);
      if (values.motion) setMotionDraft(null);
      if (values.enabled !== undefined) setMessage(settings.enabled ? "已开启 · 刷新首页生效" : "已关闭 · 刷新首页生效");
      else if (values.motion) setMessage("动效已保存 · 刷新首页生效");
      else setMessage("已保存");
    } catch (e) { setError(e instanceof Error ? e.message : "设置保存失败，请重试"); }
    finally { setBusy(false); }
  };

  const save = async (event: FormEvent) => {
    event.preventDefault();
    if (!draft) return;
    setBusy(true); setError(""); setMessage("");
    try {
      const saved = await request<HomeBannerAdmin>(`home-banners${selectedId === null ? "" : `/${selectedId}`}`, {
        method: selectedId === null ? "POST" : "PUT", body: JSON.stringify(draft),
      });
      setData(previous => previous ? { ...previous, items: selectedId === null ? [...previous.items, saved] : previous.items.map(item => item.id === saved.id ? saved : item) } : previous);
      const next = bannerDraft(saved);
      setDraft(next); setBaseline(JSON.stringify(next)); setSelectedId(saved.id);
      setMessage(saved.is_enabled ? "已保存" : "草稿已保存");
    } catch (e) { setError(e instanceof Error ? e.message : "内容保存失败"); }
    finally { setBusy(false); }
  };

  const toggle = async (item: HomeBannerAdmin) => {
    if (dirty && selectedId === item.id) { setError("请先保存或取消当前编辑，再切换发布状态。"); return; }
    setBusy(true); setError(""); setMessage("");
    try {
      const updated = await request<HomeBannerAdmin>(`home-banners/${item.id}`, { method: "PATCH", body: JSON.stringify({ is_enabled: !item.is_enabled }) });
      setData(previous => previous ? { ...previous, items: previous.items.map(row => row.id === item.id ? updated : row) } : previous);
      if (selectedId === item.id) { const next = bannerDraft(updated); setDraft(next); setBaseline(JSON.stringify(next)); }
      setMessage(updated.is_enabled ? "已启用" : "已停用");
    } catch (e) { setError(e instanceof Error ? e.message : "更新状态失败"); }
    finally { setBusy(false); }
  };

  const reorder = async (index: number, offset: number) => {
    if (!data) return;
    if (dirty) { setError("请先保存或撤销当前编辑，再调整顺序。"); return; }
    const ordered = [...data.items];
    [ordered[index], ordered[index + offset]] = [ordered[index + offset], ordered[index]];
    setBusy(true); setError(""); setMessage("");
    try {
      const next = await request<HomeBannerAdminList>("home-banners/order", { method: "POST", body: JSON.stringify({ ids: ordered.map(item => item.id) }) });
      setData(next);
      if (selectedId !== null) {
        const selected = next.items.find(item => item.id === selectedId);
        const refreshed = selected ? bannerDraft(selected) : null;
        setSelectedId(selected?.id ?? null); setDraft(refreshed);
        setBaseline(refreshed ? JSON.stringify(refreshed) : "");
      }
      setMessage("展示顺序已保存。");
    } catch (e) { setError(e instanceof Error ? e.message : "排序失败，请刷新后重试"); }
    finally { setBusy(false); }
  };

  const remove = async () => {
    if (selectedId === null || !window.confirm("删除这条内容及其点击记录？")) return;
    setBusy(true); setError("");
    try {
      await request(`home-banners/${selectedId}`, { method: "DELETE" });
      setData(previous => previous ? { ...previous, items: previous.items.filter(item => item.id !== selectedId) } : previous);
      setDraft(null); setSelectedId(null); setBaseline(""); setMessage("内容已删除。");
    } catch (e) { setError(e instanceof Error ? e.message : "删除失败"); }
    finally { setBusy(false); }
  };

  const searchContent = async () => {
    setSearching(true); setSearchMessage("");
    try {
      const response = await request<HomeBannerContentPage>(`home-banners/contents?q=${encodeURIComponent(query)}`);
      const published = response.items.filter(item => item.is_visible);
      setResults(published);
      setSearchMessage(published.length ? "" : "没有匹配的公开内容");
    } catch (e) { setSearchMessage(e instanceof Error ? e.message : "搜索失败"); }
    finally { setSearching(false); }
  };

  const pickContent = (item: HomeBannerContent) => {
    setDraft(previous => previous ? { ...previous, content_id: item.id, title: shorten(item.title, 28),
      description: shorten(item.summary || item.subtitle, 60), image_url: item.video_poster_url || item.cover_url || "",
      video_url: item.video_url || "", mobile_image_url: "", image_alt: "",
      sponsor_name: shorten(item.author_name || "AI Price Memory", 60), published_at: item.created_at,
      link_url: `/skills/${encodeURIComponent(item.slug)}`, cta_text: item.video_url ? "观看影片" : "阅读详情" } : previous);
    setResults([]); setSearchMessage("");
  };

  const change = <K extends keyof HomeBannerInput>(key: K, value: HomeBannerInput[K]) => setDraft(previous => previous ? { ...previous, [key]: value } : previous);

  return (
    <section className="banner-admin space-y-4" aria-labelledby="banner-admin-title">
      <div className="banner-admin-header">
        <div className="banner-admin-title">
          <h2 id="banner-admin-title">首页轮播</h2>
          <label className="banner-master-switch"><input type="checkbox" role="switch" aria-label="首页 Banner 总开关" checked={data?.enabled ?? false} disabled={busy || !data}
            onChange={e => void updateSetting({ enabled: e.target.checked })} /><span>{!data ? "未读取" : data.enabled ? "已开启" : "已关闭"}</span></label>
        </div>
        {data && <label className="banner-autoplay"><input type="checkbox" checked={data.autoplay} disabled={busy} onChange={e => void updateSetting({ autoplay: e.target.checked })} />自动播放</label>}
      </div>
      {error && <p className="banner-admin-error" role="alert">{error}</p>}
      {message && <p className="banner-admin-status" role="status">{message}</p>}
      {!data ? <div className="banner-admin-loading"><span>{busy ? "加载中…" : "加载失败"}</span><button type="button" className="button-secondary" disabled={busy} onClick={() => void load()}>重试</button></div> : <>
        <HomeBannerMotionEditor data={data} adsEnabled={adsEnabled} busy={busy} motion={motionDraft ?? data.motion}
          dirty={motionDirty} onChange={value => {
            setMotionDraft(JSON.stringify(value) === JSON.stringify(data.motion) ? null : value);
            setMessage("");
          }}
          onSave={() => {
            if (!motionDraft) return;
            const motion = Object.fromEntries(Object.entries(motionDraft).filter(([key, value]) => value !== data.motion[key as keyof HomeBannerMotion]));
            void updateSetting({ motion });
          }} />
        <div className="banner-admin-grid">
          <aside className="banner-admin-queue" aria-label="轮播内容及顺序">
            <div className="banner-admin-section-heading"><h3>内容</h3><span>{data.items.filter(item => item.is_enabled && (!item.ends_at || new Date(item.ends_at).getTime() > Date.now())).length} / {MAX_HOME_BANNERS} 启用</span><button type="button" className="banner-refresh" aria-label="刷新首页轮播" disabled={busy} onClick={refresh}><ArrowClockwise size={15} /></button></div>
            <div className="banner-admin-list">
              {data.items.map((item, index) => <article key={item.id} className="banner-admin-item" data-selected={selectedId === item.id}>
                <button type="button" className="banner-admin-select" disabled={busy} aria-current={selectedId === item.id ? "true" : undefined} onClick={() => edit(item)}>
                  <span className="banner-order-number">{String(index + 1).padStart(2, "0")}</span>
                  <span><strong>{item.title}</strong><small>{BANNER_KINDS[item.content_type].label}</small></span>
                </button>
                <div className="banner-admin-row-actions">
                  <button type="button" aria-label={`上移 ${item.title}`} disabled={busy || index === 0} onClick={() => void reorder(index, -1)}><ArrowUp size={14} /></button>
                  <button type="button" aria-label={`下移 ${item.title}`} disabled={busy || index === data.items.length - 1} onClick={() => void reorder(index, 1)}><ArrowDown size={14} /></button>
                </div>
                <div className="banner-admin-row-state"><span data-live={bannerStatus(item, data.enabled, adsEnabled) === "展示中"} title={bannerStatus(item, data.enabled, adsEnabled)}>{bannerStatus(item, data.enabled, adsEnabled).replace("草稿 / 已停用", "未启用").replace("待展示 · 总开关关闭", "待展示").replace("待展示 · 广告已关闭", "广告已暂停")}</span><span>{item.click_count} 次点击</span></div>
                <div className="banner-admin-row-footer"><span>{item.starts_at || item.ends_at ? `${item.starts_at ? new Date(item.starts_at).toLocaleDateString("zh-CN") : "即日起"} → ${item.ends_at ? new Date(item.ends_at).toLocaleDateString("zh-CN") : "长期"}` : "长期"}</span><button type="button" disabled={busy} onClick={() => void toggle(item)}>{item.is_enabled ? "停用" : "启用"}</button></div>
              </article>)}
              {!data.items.length && <p className="banner-admin-empty">暂无内容</p>}
            </div>
            <button type="button" className="banner-add-content tactile" disabled={busy} onClick={() => edit(null)}><Plus size={16} />新建内容</button>
          </aside>
          {draft ? <div className="banner-admin-workspace">
            <section className="banner-admin-preview" data-device={device} aria-label="Banner 内容预览">
              <div className="banner-admin-section-heading"><h3>{selectedId === null ? "新建内容" : "预览"}</h3><span>{dirty ? "未保存" : "已保存"}</span><div className="segments" role="group" aria-label="预览尺寸"><button type="button" aria-pressed={device === "desktop"} onClick={() => setDevice("desktop")}>桌面</button><button type="button" aria-pressed={device === "mobile"} onClick={() => setDevice("mobile")}>手机</button></div></div>
              <HomeBanner preview="static" mobilePreview={device === "mobile"} data={{ enabled: true, autoplay: false, motion: motionDraft ?? data.motion, items: [{ ...draft, id: selectedId ?? 0, title: draft.title || "标题" }] }} />
            </section>
            <form key={selectedId ?? "new"} className="banner-editor" onSubmit={save}>
              <fieldset disabled={busy} className="banner-editor-group"><legend>内容</legend><div className="banner-editor-fields">
                <label className="banner-editor-field">展示方式<select className="field" value={draft.image_only ? "image" : "content"} onChange={e => change("image_only", e.target.value === "image")}><option value="content">图文或视频</option><option value="image">纯图片</option></select></label>
                <label className="banner-editor-field">类型<select className="field" value={draft.content_type} onChange={e => {
                  const type = e.target.value as HomeBannerInput["content_type"];
                  setDraft(previous => previous ? { ...previous, content_type: type, ...(type === "sponsor" ? { content_id: null } : {}) } : previous);
                }}>{Object.entries(BANNER_KINDS).map(([key, kind]) => <option key={key} value={key}>{kind.badge}</option>)}</select></label>
                {(!draft.image_only || draft.content_type === "sponsor") && <label className="banner-editor-field">{draft.content_type === "sponsor" ? "赞助商" : "来源"}<input className="field" required={draft.is_enabled && draft.content_type === "sponsor"} maxLength={60} value={draft.sponsor_name} onChange={e => change("sponsor_name", e.target.value)} /></label>}
                <label className="banner-editor-field" data-wide><span className="banner-field-label">{draft.image_only ? "名称" : "标题"} <small aria-hidden="true">{Array.from(draft.title).length}/28</small></span><input className="field" required maxLength={28} value={draft.title} onChange={e => change("title", e.target.value)} /></label>
                {!draft.image_only && <label className="banner-editor-field" data-wide><span className="banner-field-label">摘要 <small aria-hidden="true">{Array.from(draft.description).length}/60</small></span><textarea className="field" rows={2} maxLength={60} value={draft.description} onChange={e => change("description", e.target.value)} /></label>}
              </div></fieldset>
              <fieldset disabled={busy} className="banner-editor-group"><legend>跳转</legend><div className="banner-editor-fields">
                {draft.content_type !== "sponsor" && <div className="banner-content-search">
                  {draft.content_id !== null ? <div className="banner-content-link"><a href={draft.link_url} target="_blank" rel="noopener noreferrer">关联文章 ↗</a><button type="button" onClick={() => change("content_id", null)}>解除关联</button></div> : <>
                    <div className="banner-content-search-row"><input className="field" aria-label="搜索站内内容" value={query} maxLength={100} placeholder="搜索站内内容" onChange={e => setQuery(e.target.value)} onKeyDown={e => { if (e.key === "Enter") { e.preventDefault(); void searchContent(); } }} />
                      <button type="button" className="button-secondary" disabled={searching} onClick={() => void searchContent()}>{searching ? "搜索中" : "搜索"}</button></div>
                    {searchMessage && <p className="banner-editor-hint" role="status">{searchMessage}</p>}
                    <div className="banner-content-results">{results.map(item => <button type="button" key={item.id} onClick={() => pickContent(item)}>{item.title}</button>)}</div>
                  </>}
                </div>}
                {!draft.image_only && <label className="banner-editor-field">按钮文字<input className="field" required maxLength={10} value={draft.cta_text} onChange={e => change("cta_text", e.target.value)} /></label>}
                <label className="banner-editor-field">点击效果<select className="field" value={draft.navigation_mode} onChange={e => change("navigation_mode", e.target.value as HomeBannerInput["navigation_mode"])}>{Object.entries(BANNER_NAVIGATION).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
                {draft.content_id === null && <label className="banner-editor-field" data-wide>地址<input className="field" required={draft.is_enabled} maxLength={1000} placeholder="/skills 或 https://…" value={draft.link_url} onChange={e => change("link_url", e.target.value)} /></label>}
              </div></fieldset>
              <details className="banner-editor-details"><summary>画面与样式<span>{draft.image_only ? "纯图片 · " : draft.video_url ? "视频 · " : ""}{draft.theme === "jade" ? "墨绿" : draft.theme === "blue" ? "深蓝" : "暖砂"}</span></summary>
                <fieldset disabled={busy} className="banner-editor-fields" aria-label="画面与样式">
                  {!draft.image_only && <label className="banner-editor-field" data-wide>视频<input className="field" maxLength={1000} placeholder="MP4 / WebM 地址（选填）" value={draft.video_url} onChange={e => change("video_url", e.target.value)} /></label>}
                  {!draft.image_only && draft.video_url && <label className="banner-autoplay banner-video-autoplay"><input type="checkbox" checked={draft.video_autoplay} onChange={e => change("video_autoplay", e.target.checked)} />静音自动预览</label>}
                  <label className="banner-editor-field" data-wide>主题<select className="field" value={draft.theme} onChange={e => change("theme", e.target.value as HomeBannerInput["theme"])}><option value="jade">墨绿</option><option value="blue">深蓝</option><option value="sand">暖砂</option></select></label>
                  <label className="banner-editor-field">{draft.image_only ? "桌面图片" : draft.video_url ? "视频封面" : "桌面配图"}<input className="field" required={draft.image_only && draft.is_enabled && !draft.mobile_image_url} maxLength={1000} placeholder="图片 URL" value={draft.image_url} onChange={e => change("image_url", e.target.value)} /></label>
                  <label className="banner-editor-field">手机封面<input className="field" maxLength={1000} placeholder="图片 URL（选填）" value={draft.mobile_image_url} onChange={e => change("mobile_image_url", e.target.value)} /></label>
                  {(draft.image_only || draft.video_url) && <label className="banner-editor-field" data-wide>Logo<input className="field" maxLength={1000} placeholder="原始 Logo URL（选填）" value={draft.logo_url} onChange={e => change("logo_url", e.target.value)} /></label>}
                  <label className="banner-editor-field" data-wide>图片说明<input className="field" maxLength={160} placeholder="画面中的补充信息（选填）" value={draft.image_alt} onChange={e => change("image_alt", e.target.value)} /></label>
                </fieldset>
              </details>
              <details className="banner-editor-details"><summary>排期<span>{draft.starts_at || draft.ends_at ? "已设置" : "长期"}</span></summary>
                <fieldset disabled={busy} className="banner-editor-fields" aria-label="排期">
                  <span className="banner-editor-hint banner-schedule-zone">{timezone || "当前时区"}</span>
                  <label className="banner-editor-field">开始时间<input className="field" type="datetime-local" value={localDateTime(draft.starts_at)} onChange={e => change("starts_at", utcDateTime(e.target.value))} /></label>
                  <label className="banner-editor-field">结束时间<input className="field" type="datetime-local" value={localDateTime(draft.ends_at)} onChange={e => change("ends_at", utcDateTime(e.target.value))} /></label>
                  {draft.content_type === "news" && <label className="banner-editor-field" data-wide>资讯发布日期<input className="field" type="datetime-local" value={localDateTime(draft.published_at)} onChange={e => change("published_at", utcDateTime(e.target.value))} /></label>}
                </fieldset>
              </details>
              <div className="banner-editor-actions">
                <label className="banner-master-switch"><input type="checkbox" role="switch" aria-label="启用这条内容" checked={draft.is_enabled} disabled={busy} onChange={e => change("is_enabled", e.target.checked)} /><span>{draft.is_enabled ? "已启用" : "草稿"}</span></label>
                <div className="banner-editor-buttons">
                  {selectedId !== null && <button type="button" className="banner-delete" aria-label="删除这条内容" title="删除" disabled={busy} onClick={() => void remove()}><Trash size={16} /></button>}
                  <button type="button" className="button-secondary" disabled={busy || !dirty} onClick={() => { setDraft(JSON.parse(baseline) as HomeBannerInput); setResults([]); setSearchMessage(""); setError(""); }}>撤销</button>
                  <button className="button-primary tactile" type="submit" disabled={busy}>{busy ? "保存中…" : "保存"}</button>
                </div>
              </div>
            </form>
          </div> : <p className="banner-admin-empty">未选择内容</p>}
        </div>
      </>}
    </section>
  );
}
