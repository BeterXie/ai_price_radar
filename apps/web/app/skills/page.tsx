import type { Metadata } from "next";
import { SITE_URL } from "@/lib/site";
import Link from "next/link";
import { redirect } from "next/navigation";
import { ListBullets, MagnifyingGlass, SquaresFour } from "@phosphor-icons/react/ssr";
import { getSkills } from "@/lib/api";
import { getTotalPages, PaginationNav, parsePage } from "@/components/pagination-nav";
import { CatalogScrollNav } from "@/components/catalog-scroll-nav";
import { SkillCard } from "@/components/skills/skill-card";
import { skillKinds } from "@/lib/skill-kinds";
import { formatSeoTitle } from "@/lib/seo-text";

export const dynamic = "force-dynamic";

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

export async function generateMetadata({ searchParams }: { searchParams: SearchParams }): Promise<Metadata> {
  const params = await searchParams;
  const hasParams = Object.keys(params).length > 0;
  const title = "AI 技能实验室｜降智体检、模型 PK 与实用 Skills";
  const description = "全网大模型抗降智体检测试、模型实测 PK 对决、真实动效产物在线对比，以及来自社区顶尖开发者的实用 Agent Skills 与前沿技巧分享。";
  return {
    title: formatSeoTitle(title),
    description,
    alternates: { canonical: `${SITE_URL}/skills` },
    robots: { index: !hasParams, follow: true },
    openGraph: {
      title,
      description,
      url: `${SITE_URL}/skills`,
      type: "website",
    },
  };
}

const SKILLS_PAGE_SIZE = 20;
const CATEGORIES = [["", "全部"], ...Object.entries(skillKinds)] as const;

function single(params: Record<string, string | string[] | undefined>, key: string): string {
  const value = params[key];
  return Array.isArray(value) ? value[value.length - 1] || "" : value || "";
}

export default async function SkillsPage({ searchParams }: { searchParams: SearchParams }) {
  const params = await searchParams;
  const kind = single(params, "kind");
  const tag = single(params, "tag");
  const model = single(params, "model");
  const query = single(params, "q");
  const page = parsePage(single(params, "page"), SKILLS_PAGE_SIZE);
  const view = single(params, "view") === "list" ? "list" : "card";

  const queryParams = new URLSearchParams();
  if (kind) queryParams.set("kind", kind);
  if (tag) queryParams.set("tag", tag);
  if (model) queryParams.set("model", model);
  if (query) queryParams.set("q", query);
  queryParams.set("page", String(page));
  queryParams.set("page_size", String(SKILLS_PAGE_SIZE));

  const skillsData = await getSkills(queryParams.toString());
  const items = skillsData?.items || [];
  const total = skillsData?.total || 0;
  const allTags = skillsData?.all_tags || [];
  const totalPages = getTotalPages(total, SKILLS_PAGE_SIZE);
  const navigationParams = new URLSearchParams(queryParams);
  navigationParams.delete("page_size");
  if (view === "list") navigationParams.set("view", "list");

  const pageHref = (nextPage: number) => {
    const next = new URLSearchParams(navigationParams);
    if (nextPage > 1) next.set("page", String(nextPage));
    else next.delete("page");
    next.delete("page_size");
    const value = next.toString();
    return value ? `/skills?${value}` : "/skills";
  };

  if (total > 0 && page > totalPages) redirect(pageHref(totalPages));

  const tabHref = (k: string) => {
    const next = new URLSearchParams(navigationParams);
    next.delete("page");
    next.delete("page_size");
    if (k) next.set("kind", k);
    else next.delete("kind");
    const s = next.toString();
    return s ? `/skills?${s}` : "/skills";
  };

  const tagHref = (t: string) => {
    const next = new URLSearchParams(navigationParams);
    next.delete("page");
    next.delete("page_size");
    if (t === tag) next.delete("tag");
    else next.set("tag", t);
    const s = next.toString();
    return s ? `/skills?${s}` : "/skills";
  };

  const viewHref = (nextView: "card" | "list") => {
    const next = new URLSearchParams(navigationParams);
    if (nextView === "list") next.set("view", "list");
    else next.delete("view");
    if (page === 1) next.delete("page");
    const value = next.toString();
    return value ? `/skills?${value}` : "/skills";
  };

  return (
    <main className="shell skills-page">
      <header className="page-hero">
        <div>
          <h1 className="page-title">技能与实验室</h1>
          <p className="lede">对比模型表现，查找开源技能和实用教程。</p>
        </div>
        <form action="/skills" method="GET" className="skills-search search-shell" role="search" aria-label="搜索技能与文章">
          {kind ? <input type="hidden" name="kind" value={kind} /> : null}
          {tag ? <input type="hidden" name="tag" value={tag} /> : null}
          {model ? <input type="hidden" name="model" value={model} /> : null}
          {view === "list" ? <input type="hidden" name="view" value="list" /> : null}
          <div className="relative flex-1">
            <MagnifyingGlass size={16} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-[color:var(--muted)]" />
            <input
              type="text"
              name="q"
              defaultValue={query}
              placeholder="搜索技能或作者" aria-label="搜索技能、作者或关键词"
              className="min-h-11 w-full bg-transparent pl-10 pr-2 text-base outline-none"
            />
          </div>
          <button
            type="submit"
            className="button-primary"
          >
            搜索
          </button>
        </form>
      </header>

      <div className="skills-toolbar">
        <CatalogScrollNav className="skill-categories" label="实验室分类" activeKey={kind}>
          {CATEGORIES.map(([value, label]) => (
            <Link key={value} href={tabHref(value)} scroll={false} aria-current={kind === value ? "page" : undefined}>
              <span>{label}</span>
            </Link>
          ))}
        </CatalogScrollNav>
        <div role="group" aria-label="文章展示方式" className="skill-views">
          {(["card", "list"] as const).map(mode => {
            const ModeIcon = mode === "card" ? SquaresFour : ListBullets;
            const label = mode === "card" ? "卡片展示" : "列表展示";
            return (
              <Link key={mode} href={viewHref(mode)} scroll={false} title={label}
                aria-label={label} aria-current={view === mode ? "true" : undefined}>
                <span><ModeIcon size={18} weight={view === mode ? "bold" : "regular"} aria-hidden /></span>
              </Link>
            );
          })}
        </div>
      </div>
      {allTags.length > 0 && (
        <CatalogScrollNav className="skill-tags" label="热门标签" activeKey={tag}>
          {Array.from(new Set([...(tag ? [tag] : []), ...allTags.slice(0, 6)])).map(t => (
            <Link key={t} href={tagHref(t)} scroll={false} aria-current={t === tag ? "page" : undefined}>
              <span>#{t}</span>
            </Link>
          ))}
        </CatalogScrollNav>
      )}
      <div className="skills-results">
        <h2>{kind || query || model || tag ? "筛选结果" : "全部内容"} <span>{total}</span></h2>
        <span>置顶优先，按发布时间排序</span>
      </div>

      {/* Skills Collection */}
      {items.length > 0 ? (
        <div className="skill-collection" data-view={view}>
          {items.map((skill) => (
            <SkillCard key={skill.id} skill={skill} view={view} model={model} tag={tag} />
          ))}
        </div>
      ) : (
        <div className="empty-state">
          <p className="text-sm text-[color:var(--muted)]">没有找到匹配的内容</p>
          <Link href={view === "list" ? "/skills?view=list" : "/skills"} className="text-action">
            查看全部技能
          </Link>
        </div>
      )}
      <PaginationNav page={page} totalPages={totalPages} hrefForPage={pageHref} ariaLabel="技能分页" />
    </main>
  );
}
