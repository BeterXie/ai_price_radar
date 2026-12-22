"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import {
  ArrowUpRight, ArrowsDownUp, BookmarkSimple, Calculator, CaretDown, CaretRight,
  Code, Key, MagnifyingGlass, Scales, XCircle,
} from "@phosphor-icons/react";
import { ToolMark } from "./tool-mark";
import { skillsDirectoryHref, TOOLS_PATH } from "@/lib/mobile-tabbar";
import { CatalogScrollNav } from "@/components/catalog-scroll-nav";
import { LiquidGlassLayers } from "@/components/motion/liquid-glass";
import { AI_TOOLS, matchesTool, normalizeToolScope, TOOL_CATEGORIES, toolDirectoryHref, toolPath, type AiTool, type ToolScope } from "@/lib/ai-tools";
import { brandCatalogPath } from "@/lib/catalog";
import { TOOL_SHORTCUTS } from "@/lib/tool-shortcuts";

const SAVED_KEY = "pricememo:saved-tools";
const SHORTCUT_ICONS = [Key, Calculator, Scales, Code];

function ToolCard({ tool, saved, onSave }: { tool: AiTool; saved: boolean; onSave: () => void }) {
  const domain = new URL(tool.url).hostname.replace(/^www\./, "");
  return (
    <article className="ai-card">
      <Link className="ai-site" href={toolPath(tool.id)} prefetch={false} aria-label={tool.name + " 详情"}>
        <ToolMark tool={tool} />
        <span>
          <strong>{tool.name}</strong>
          <span className="ai-description">{tool.summary}</span>
        </span>
      </Link>
      <button type="button" className="ai-save" aria-label={"收藏 " + tool.name} aria-pressed={saved}
        title={saved ? "取消收藏" : "收藏到此浏览器"} onClick={onSave}>
        <BookmarkSimple weight={saved ? "fill" : "regular"} size={19} aria-hidden />
      </button>
      <div className="ai-caption">
        <a className="ai-domain" href={tool.url} target="_blank" rel="noopener noreferrer"
          aria-label={tool.name + " 官网（新标签页打开）"}>{domain}<ArrowUpRight size={14} aria-hidden /></a>
        {tool.brand && <Link href={brandCatalogPath(tool.brand)} prefetch={false}
          aria-label={"查 " + tool.name + " 报价"}>查报价<CaretRight size={13} weight="bold" aria-hidden /></Link>}
      </div>
    </article>
  );
}

export function AiToolDirectory({ children, skillsContent, initialScope = "tools", initialQuery = "" }: {
  children: ReactNode;
  skillsContent?: ReactNode;
  initialScope?: ToolScope | "tools" | "skills";
  initialQuery?: string;
}) {
  const router = useRouter();
  const [query, setQuery] = useState(initialQuery);
  const [scope, setScope] = useState<ToolScope>(normalizeToolScope(initialScope));
  const [saved, setSaved] = useState<string[]>([]);
  const [storageFailed, setStorageFailed] = useState(false);
  const search = useRef<HTMLInputElement>(null);
  const more = useRef<HTMLDetailsElement>(null);
  const syncedScope = normalizeToolScope(initialScope);
  useEffect(() => {
    setScope(syncedScope);
    setQuery(initialQuery);
  }, [syncedScope, initialQuery]);
  function selectScope(next: ToolScope) {
    setScope(next);
    router.push(toolDirectoryHref(next, query, window.location.search), { scroll: false });
  }
  function submitSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    router.push(toolDirectoryHref(scope, query, window.location.search), { scroll: false });
  }

  useEffect(() => {
    try {
      const ids: unknown = JSON.parse(localStorage.getItem(SAVED_KEY) || "[]");
      if (Array.isArray(ids)) setSaved(AI_TOOLS.filter(tool => ids.includes(tool.id)).map(tool => tool.id));
    } catch { setStorageFailed(true); }
  }, []);

  function toggleSaved(id: string) {
    const next = saved.includes(id) ? saved.filter(key => key !== id) : [...saved, id];
    setSaved(next);
    try {
      localStorage.setItem(SAVED_KEY, JSON.stringify(next));
      setStorageFailed(false);
    } catch { setStorageFailed(true); }
  }

  function reset() {
    setQuery("");
    setScope("全部");
    router.push(TOOLS_PATH, { scroll: false });
    search.current?.focus();
  }
  function clearSearch() {
    setQuery("");
    search.current?.focus();
    const href = toolDirectoryHref(scope, "", window.location.search);
    if (href !== window.location.pathname + window.location.search) router.push(href, { scroll: false });
  }

  const term = query.trim().toLowerCase();
  const shortcuts = TOOL_SHORTCUTS.filter(({ label, summary }) => (label + summary).toLowerCase().includes(term));
  const visibleShortcuts = scope === "Skills 技能库" ? TOOL_SHORTCUTS : shortcuts;
  const results = AI_TOOLS.filter(tool => {
    if (scope === "Skills 技能库") return false;
    if (scope === "可查报价" && !tool.brand) return false;
    if (scope === "我的收藏" && !saved.includes(tool.id)) return false;
    if (scope !== "全部" && scope !== "可查报价" && scope !== "我的收藏" && scope !== tool.category) return false;
    return matchesTool(tool, term);
  });
  const grouped = scope === "全部" && !term;
  const sections = grouped
    ? TOOL_CATEGORIES.map(name => ({ name, entries: results.filter(tool => tool.category === name) }))
    : [{ name: scope === "全部" ? "搜索结果" : scope, entries: results }];
  const noSaved = scope === "我的收藏" && !saved.length;
  const viewingSkills = scope === "Skills 技能库";
  const showEmpty = results.length === 0 && (!term || shortcuts.length === 0 || scope !== "全部");
  const showShortcutsOnly = results.length === 0 && Boolean(term) && shortcuts.length > 0 && scope === "全部";

  return <>
    <header className="page-hero ai-tools-heading">
      <div>
        <h1 className="page-title">AI 工具</h1>
        <span>{scope === "Skills 技能库" ? "社区 Skills" : AI_TOOLS.length + " 款工具"}</span>
      </div>
      <form className="ai-search" role="search" aria-label="工具与技能搜索" onSubmit={submitSearch}>
        <MagnifyingGlass size={21} aria-hidden />
        <input ref={search} type="search" value={query} aria-label="搜索工具名称或技能"
          placeholder={scope === "Skills 技能库" ? "搜索技能库，如 agent、设计、浏览器" : "搜索名称或用途，如翻译、PPT"}
          onChange={event => setQuery(event.target.value)} />
        {query && <button type="button" aria-label="清空搜索" onClick={clearSearch}><XCircle size={20} weight="fill" aria-hidden /></button>}
        <button type="submit" className="sr-only" aria-label="提交搜索">搜索</button>
      </form>
    </header>

    {visibleShortcuts.length > 0 && <section className="ai-shortcuts" aria-labelledby="tools-section-utilities">
      <div className="ai-section-title">
        <h2 id="tools-section-utilities">站内工具</h2>
        <details ref={more} className="ai-more" onBlur={event => {
          if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false;
        }} onKeyDown={event => {
          if (event.key === "Escape" && event.currentTarget.open) {
            event.currentTarget.open = false;
            event.currentTarget.querySelector("summary")?.focus();
          }
        }}>
          <summary>行情与指南<CaretDown size={15} aria-hidden /></summary>
          <nav className="lg-chrome" aria-label="行情与指南" onClick={() => { if (more.current) more.current.open = false; }}>
            <LiquidGlassLayers variant="regular" cornerRadius={16} />
            <div className="lg-scroll-body">{children}</div>
          </nav>
        </details>
      </div>
      <div className="ai-shortcut-list">
        {visibleShortcuts.map(item => {
          const Icon = SHORTCUT_ICONS[TOOL_SHORTCUTS.indexOf(item)];
          return <Link key={item.href} href={item.href} prefetch={false}>
            <span className="ai-shortcut-icon"><Icon size={21} aria-hidden /></span>
            <span><strong>{item.label}</strong><small>{item.summary}</small></span>
            <CaretRight size={15} aria-hidden />
          </Link>;
        })}
      </div>
    </section>}

    <div className="ai-filters">
      <CatalogScrollNav as="div" role="group" className="ai-categories" label="用途分类" activeKey={scope}>
        {(["全部", ...TOOL_CATEGORIES, "Skills 技能库"] as const).map(name => (
          <button type="button" key={name} data-active={scope === name} aria-pressed={scope === name}
            onClick={() => selectScope(name)}>{name}</button>
        ))}
      </CatalogScrollNav>
      <div className="ai-views" role="group" aria-label="快捷筛选">
        <button type="button" aria-pressed={scope === "可查报价"} onClick={() => selectScope(scope === "可查报价" ? "全部" : "可查报价")}>
          <ArrowsDownUp size={17} aria-hidden />可查报价
        </button>
        <button type="button" aria-pressed={scope === "我的收藏"} onClick={() => selectScope(scope === "我的收藏" ? "全部" : "我的收藏")}>
          <BookmarkSimple size={17} weight={scope === "我的收藏" ? "fill" : "regular"} aria-hidden />我的收藏{saved.length > 0 && <span key={saved.length} className="bencho-pulse-pop">{saved.length}</span>}
        </button>
      </div>
    </div>

    {viewingSkills && <div className="ai-skill-results">
      {skillsContent ?? <p role="status">正在读取技能库…</p>}
    </div>}
    {!viewingSkills && <div className="ai-sections">
      <span className="sr-only" role="status">{scope}，找到 {results.length} 款 AI 工具{term && shortcuts.length ? "，另有 " + shortcuts.length + " 个站内工具" : ""}</span>
      {storageFailed && <p role="status">浏览器无法保存收藏，此次更改只在当前页面生效。</p>}
      {results.length > 0 && sections.map(({ name, entries }) => (
        <section key={name} aria-label={name}>
          <div className="ai-section-title">
            <h2>{name}<span>{entries.length}</span></h2>
            {scope === "我的收藏" && !storageFailed && <small>保存在当前浏览器</small>}
          </div>
          <div className="ai-grid">
            {entries.map(tool => (
              <ToolCard key={tool.id} tool={tool} saved={saved.includes(tool.id)} onSave={() => toggleSaved(tool.id)} />
            ))}
          </div>
        </section>
      ))}
      {showEmpty && (
        <div className="ai-empty">
          {noSaved && <BookmarkSimple size={32} aria-hidden />}
          {!noSaved && <MagnifyingGlass size={32} aria-hidden />}
          <h2>{noSaved ? "还没有收藏工具" : "没找到匹配的工具"}</h2>
          <p>{noSaved ? "点击工具右上角的书签，即可在这里找到它。" : "试试其他关键词，或返回全部工具。"}</p>
          <button type="button" onClick={reset}>查看全部工具</button>
        </div>
      )}
      {showShortcutsOnly &&
        <button type="button" className="ai-reset" onClick={reset}>查看全部工具</button>}
    </div>}
  </>;
}
