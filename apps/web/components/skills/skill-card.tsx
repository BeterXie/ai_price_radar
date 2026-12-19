"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { CaretRight, Check, Copy, PushPin, Star } from "@phosphor-icons/react";
import type { CommunitySkillSummary } from "@/lib/types";
import { recordSkillCopy } from "@/lib/skill-events";
import { SkillKind } from "./skill-kind";
import { ContentCover } from "./content-cover";

export function SkillCard({ skill, view = "card", model = "", tag = "" }: { skill: CommunitySkillSummary; view?: "card" | "list"; model?: string; tag?: string }) {
  const router = useRouter();
  const [copyState, setCopyState] = useState<"idle" | "copied" | "failed">("idle");
  const isList = view === "list";
  const illustrated = skill.kind !== "skill";
  const href = `/skills/${encodeURIComponent(skill.slug)}`;

  const copyPayload = skill.install_command || skill.prompt_template;
  const visibleTopics = (topics: string[] = [], selected: string) => {
    const match = topics.find(topic => selected && topic.toLowerCase() === selected.toLowerCase());
    if (isList) return match ? [match] : [];
    if (!match) return topics.slice(0, 2);
    return [match, ...topics.filter(topic => topic !== match)].slice(0, 2);
  };
  const models = visibleTopics(skill.target_models, model);
  const tags = visibleTopics(skill.tags, tag);
  const copyLabels = { idle: skill.install_command ? "复制命令" : "复制提示词", copied: "已复制", failed: "复制失败" };
  const copyTimer = useRef<number | undefined>(undefined);
  const copyGeneration = useRef(0);
  useEffect(() => () => {
    copyGeneration.current++;
    window.clearTimeout(copyTimer.current);
  }, []);

  const handleCardClick = (e: React.MouseEvent) => {
    const target = e.target as HTMLElement;
    // Don't navigate if user clicked an interactive button or selected text
    if (target.closest("button") || target.closest("a")) return;
    if (typeof window !== "undefined" && window.getSelection()?.toString()) return;
    router.push(href);
  };

  const handleCopy = async (e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    if (!copyPayload) return;
    const generation = ++copyGeneration.current;
    window.clearTimeout(copyTimer.current);
    try {
      await navigator.clipboard.writeText(copyPayload);
      recordSkillCopy(skill.slug).catch(() => {});
      if (generation !== copyGeneration.current) return;
      setCopyState("copied");
    } catch {
      if (generation !== copyGeneration.current) return;
      setCopyState("failed");
    }
    copyTimer.current = window.setTimeout(() => setCopyState("idle"), 2000);
  };

  return (
    <article onClick={handleCardClick} className={illustrated ? "skill-entry news-entry" : "skill-entry"}>
      {illustrated && <ContentCover skill={skill} />}
      <div className="skill-entry-content">
        <div className="skill-entry-info">
          <SkillKind kind={skill.kind} />
          {skill.is_pinned && <span className="skill-pinned"><PushPin size={13} weight="fill" aria-hidden />置顶</span>}
          {skill.created_at && <time dateTime={skill.created_at}>{skill.created_at.slice(0, 10)}</time>}
          {skill.stars_count > 0 && (
            <span className="skill-stars" aria-label={`${skill.stars_count} Stars`}>
              <Star size={14} weight="fill" aria-hidden />
              {skill.stars_count >= 1000 ? `${(skill.stars_count / 1000).toFixed(1)}k` : skill.stars_count}
            </span>
          )}
        </div>
        <h3><Link href={href} prefetch={false}>{skill.title}</Link></h3>
        {illustrated ? (
          (skill.summary || skill.subtitle) && <p className="skill-excerpt">{skill.summary || skill.subtitle}</p>
        ) : <>
          {skill.subtitle && <p className="skill-excerpt">{skill.subtitle}</p>}
          {skill.summary && skill.summary !== skill.subtitle && <p className="skill-excerpt">{skill.summary}</p>}
        </>}
        {Boolean(models.length || tags.length) && (
          <div className="skill-topics">
            {models.map(value => <span key={value}>{value}</span>)}
            {tags.map(value => <span key={value}>#{value}</span>)}
          </div>
        )}
      </div>
      <div className="skill-entry-actions">
        <span className="skill-author">{skill.author_name || "社区精选"}</span>
        {copyPayload && (
          <button type="button" onClick={handleCopy} title={skill.install_command ? "复制安装命令" : "复制测试 Prompt"}>
            {copyState === "copied" ? <Check size={15} aria-hidden /> : <Copy size={15} aria-hidden />}
            <span aria-live="polite">{copyLabels[copyState]}</span>
          </button>
        )}
        <Link href={href} prefetch={false} aria-label={`查看详情 · ${skill.title}`}>详情<CaretRight size={13} weight="bold" aria-hidden /></Link>
      </div>
    </article>
  );
}
