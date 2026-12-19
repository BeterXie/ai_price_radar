"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowSquareOut,
  Check,
  Copy,
  Eye,
  GithubLogo,
  Star,
} from "@phosphor-icons/react";
import type { CommunitySkillDetail } from "@/lib/types";
import { recordSkillCopy } from "@/lib/skill-events";
import { PelicanArena } from "@/components/skills/pelican-arena";
import { PelicanAstraComparison } from "@/components/skills/pelican-astra-comparison";
import { CrabArena } from "@/components/skills/crab-arena";
import { MarkdownView } from "@/components/skills/markdown-view";
import { DemoIframe } from "@/components/skills/demo-iframe";
import { safeExternalHttpsUrl, safeInternalDemoPath } from "@/lib/safe-url";
import { SharePageButton } from "@/components/share-page-button";
import { SkillKind } from "./skill-kind";
import { contentParent } from "@/lib/skill-kinds";
import { useSkillNavigation } from "./skill-navigation";

export function SkillDetailView({ skill }: { skill: CommunitySkillDetail }) {
  useSkillNavigation(skill.kind, skill.slug);
  const parent = contentParent(skill.kind);
  const [copiedCmd, setCopiedCmd] = useState(false);
  const [copiedPrompt, setCopiedPrompt] = useState(false);
  const viewedSlug = useRef("");
  const [counts, setCounts] = useState({ view_count: skill.view_count, copy_count: skill.copy_count });
  useEffect(() => {
    if (viewedSlug.current === skill.slug) return;
    viewedSlug.current = skill.slug;
    fetch(`/api/v1/skills/${encodeURIComponent(skill.slug)}/view`, { method: "POST" })
      .then((response) => response.ok ? response.json() : null)
      .then((value) => { if (viewedSlug.current === skill.slug && value) setCounts(value); }).catch(() => {});
  }, [skill.slug]);

  const repoUrl = safeExternalHttpsUrl(skill.repo_url);
  const authorUrl = safeExternalHttpsUrl(skill.author_url);
  const demoUrl = safeInternalDemoPath(skill.demo_url);

  const handleCopyInstall = async () => {
    if (!skill.install_command) return;
    try {
      await navigator.clipboard.writeText(skill.install_command);
      setCopiedCmd(true);
      recordSkillCopy(skill.slug).catch(() => {});
      setTimeout(() => setCopiedCmd(false), 2000);
    } catch {}
  };

  const handleCopyPrompt = async () => {
    if (!skill.prompt_template) return;
    try {
      await navigator.clipboard.writeText(skill.prompt_template);
      setCopiedPrompt(true);
      recordSkillCopy(skill.slug).catch(() => {});
      setTimeout(() => setCopiedPrompt(false), 2000);
    } catch {}
  };

  return (
    <article className="shell skill-detail" data-demo={skill.demo_type === "none" ? undefined : skill.demo_type}>
      {/* Breadcrumb & Top Bar */}
      <div className="skill-detail-toolbar">
        {/* Keep the escape route independent of a stalled client navigation. */}
        <a
          href={parent.path}
          className="inline-flex items-center gap-1.5 font-medium text-[color:var(--muted)] transition hover:text-[color:var(--foreground)]"
        >
          <ArrowLeft size={14} />
          <span>返回{parent.name}</span>
        </a>

        <SharePageButton path={`/skills/${encodeURIComponent(skill.slug)}`} />
      </div>

      {/* Main Header */}
      <header className="mt-6">
        <div className="flex flex-wrap items-center gap-2">
          <SkillKind kind={skill.kind} />

          {skill.stars_count > 0 ? (
            <span className="inline-flex items-center gap-1 rounded-md border border-[color:var(--line)] bg-[color:var(--card)] px-2.5 py-1 text-xs font-semibold text-[color:var(--muted)]">
              <Star size={13} weight="fill" className="text-amber-500" />
              {skill.stars_count >= 1000 ? `${(skill.stars_count / 1000).toFixed(1)}k Stars` : `${skill.stars_count} Stars`}
            </span>
          ) : null}

          {repoUrl ? (
            <a
              href={repoUrl}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 rounded-md border border-[color:var(--line)] bg-[color:var(--card)] px-2.5 py-1 text-xs font-semibold text-[color:var(--foreground)] transition hover:bg-[color:var(--hover)]"
            >
              <GithubLogo size={14} />
              <span>官方开源仓库</span>
              <ArrowSquareOut size={12} />
            </a>
          ) : null}
        </div>

        <h1 className="mt-3 text-2xl font-bold tracking-tight text-[color:var(--foreground)] sm:text-3xl lg:text-4xl">
          {skill.title}
        </h1>

        {skill.subtitle ? (
          <p className="mt-2 text-base font-medium text-[color:var(--muted)] sm:text-lg">
            {skill.subtitle}
          </p>
        ) : null}

        {/* Metadata Row */}
        <div className="skill-byline">
          {skill.author_name ? (
            <div>
              作者{" "}
              {authorUrl ? (
                <a
                  href={authorUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="font-semibold text-[color:var(--foreground)] underline underline-offset-2 hover:opacity-80"
                >
                  {skill.author_name}
                </a>
              ) : (
                <strong className="font-semibold text-[color:var(--foreground)]">{skill.author_name}</strong>
              )}
            </div>
          ) : null}

          <div className="inline-flex items-center gap-1">
            <Eye size={14} />
            <span>{counts.view_count} 次浏览</span>
          </div>

          <div className="inline-flex items-center gap-1">
            <Copy size={14} />
            <span>{counts.copy_count} 次复制</span>
          </div>

          <div>
            适用模型{" "}
            {skill.target_models?.length ? (
              <span className="font-medium text-[color:var(--foreground)]">
                {skill.target_models.join(" / ")}
              </span>
            ) : (
              "通用"
            )}
          </div>
          <time dateTime={skill.created_at}>发布 {skill.created_at.slice(0, 10)}</time>
          {skill.updated_at.slice(0, 10) !== skill.created_at.slice(0, 10) && <time dateTime={skill.updated_at}>更新 {skill.updated_at.slice(0, 10)}</time>}
        </div>
      </header>

      {/* Quick Action Commands / Prompts */}
      {skill.install_command ? (
        <div className="mt-6 overflow-hidden rounded-xl border border-[color:var(--line-strong)] bg-neutral-900 text-neutral-100 p-4 font-mono text-xs sm:text-sm">
          <div className="flex items-center justify-between text-neutral-400 text-xs mb-2">
            <span>安装命令</span>
            <button
              type="button"
              onClick={handleCopyInstall}
              className="inline-flex items-center gap-1 rounded bg-neutral-800 px-2 py-1 text-white hover:bg-neutral-700 transition"
            >
              {copiedCmd ? <Check size={13} className="text-emerald-400" /> : <Copy size={13} />}
              <span>{copiedCmd ? "已复制命令" : "复制命令"}</span>
            </button>
          </div>
          <div className="overflow-x-auto select-all leading-relaxed text-emerald-400">
            $ {skill.install_command}
          </div>
        </div>
      ) : null}

      {skill.prompt_template && skill.demo_type !== "pelican_arena" ? (
        <div className="mt-6 rounded-xl border border-dashed border-[color:var(--brand-line)] bg-[color:var(--brand-soft)]/40 p-4 text-xs sm:text-sm">
          <div className="flex items-center justify-between text-[color:var(--brand-strong)] font-semibold mb-1.5">
            <span>测试提示词</span>
            <button
              type="button"
              onClick={handleCopyPrompt}
              className="inline-flex items-center gap-1 font-bold underline underline-offset-2 hover:opacity-80"
            >
              {copiedPrompt ? <Check size={13} /> : <Copy size={13} />}
              <span>{copiedPrompt ? "已复制 Prompt" : "复制 Prompt"}</span>
            </button>
          </div>
          <div className="font-mono text-[color:var(--foreground)] select-all leading-relaxed">
            {skill.prompt_template}
          </div>
        </div>
      ) : null}

      {/* Interactive Pelican Arena Viewer */}
      {skill.demo_type === "pelican_arena" ? (
        <PelicanArena promptText={skill.prompt_template} skillSlug={skill.slug} />
      ) : null}

      {skill.demo_type === "pelican_astra_comparison" ? <PelicanAstraComparison /> : null}

      {/* Interactive Crab Arena Viewer (Model PK) */}
      {skill.demo_type === "crab_arena" ? (
        <CrabArena promptText={skill.prompt_template} skillSlug={skill.slug} />
      ) : null}

      {/* Standalone Iframe Viewer (e.g. Bajie or VictorDesign) */}
      {skill.demo_type === "iframe" && demoUrl ? (
        <div className="mt-8 rounded-2xl border border-[color:var(--line)] bg-[color:var(--panel)] p-4 shadow-sm sm:p-6">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-lg font-bold text-[color:var(--foreground)]">在线效果演示</h2>
            <a
              href={demoUrl}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 text-xs font-medium text-[color:var(--brand-strong)] underline underline-offset-2"
            >
              <span>新窗口全屏打开</span>
              <ArrowSquareOut size={13} />
            </a>
          </div>
          <div className="relative aspect-[4/5] w-full overflow-hidden rounded-xl border border-[color:var(--line-strong)] bg-neutral-900 shadow-inner sm:aspect-[16/10]">
            <DemoIframe
              src={demoUrl}
              title={skill.title}
              className="h-full w-full border-0 bg-white"
            />
          </div>
        </div>
      ) : null}

      {/* Markdown Body Content */}
      <div className={skill.demo_type === "pelican_astra_comparison" ? "article-body pelican-article-body" : "article-body"}>
        <MarkdownView content={skill.content_markdown} pageTitle={skill.title} />
      </div>

      {/* Conversion Banner: Related Product */}
      {skill.related_product ? (
        <div className="skill-related">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <span className="inline-block rounded-full bg-[color:var(--brand-strong)]/10 px-2.5 py-0.5 text-xs font-bold text-[color:var(--brand-strong)]">
                相关订阅
              </span>
              <h3 className="mt-2 text-lg font-bold text-[color:var(--foreground)] sm:text-xl">
                {skill.related_product.display_name} 的最新报价
              </h3>
              <p className="mt-1 text-xs sm:text-sm text-[color:var(--muted)]">
                比较店铺价格、交付方式与质保条件。
              </p>
            </div>

            <Link
              href={`/products/${encodeURIComponent(skill.related_product.slug)}`}
              className="inline-flex shrink-0 items-center justify-center gap-2 rounded-xl bg-[color:var(--foreground)] px-5 py-3 text-sm font-bold text-[color:var(--panel)] shadow-sm transition hover:opacity-90 active:scale-95"
            >
              <span>查看报价</span>
              <span>➔</span>
            </Link>
          </div>
        </div>
      ) : null}
    </article>
  );
}
