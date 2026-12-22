import Link from "next/link";
import { redirect } from "next/navigation";
import { ListBullets, MagnifyingGlass, SquaresFour } from "@phosphor-icons/react/ssr";
import { getSkills } from "@/lib/api";
import { getTotalPages, PaginationNav, parsePage } from "@/components/pagination-nav";
import { CatalogScrollNav } from "@/components/catalog-scroll-nav";
import { SlidingGroup } from "@/components/motion/sliding-segments";
import { SkillCard } from "@/components/skills/skill-card";
import { skillKinds } from "@/lib/skill-kinds";
import { NEWS_PATH, SKILLS_CATEGORY_HREF, TOOLS_PATH } from "@/lib/mobile-tabbar";

const SKILLS_PAGE_SIZE = 20;
const NEWS_KINDS = ["article", "benchmark", "pk"] as const;
export type ContentParams = Record<string, string | string[] | undefined>;

function single(params: Record<string, string | string[] | undefined>, key: string): string {
  const value = params[key];
  return Array.isArray(value) ? value[value.length - 1] || "" : value || "";
}

export async function ContentIndex({ params, skills = false, embedded = false }: { params: ContentParams; skills?: boolean; embedded?: boolean }) {
  const requested = single(params, "kind");
  const kind = skills ? "skill" : NEWS_KINDS.find(value => value === requested) ?? "article";
  const base = skills ? TOOLS_PATH : NEWS_PATH;
  const tag = single(params, "tag");
  const model = single(params, "model");
  const query = single(params, "q").trim().slice(0, 100);
  const page = parsePage(single(params, "page"), SKILLS_PAGE_SIZE);
  const view = single(params, "view") === "card" ? "card" : "list";

  const queryParams = new URLSearchParams({ kind });
  if (tag) queryParams.set("tag", tag.slice(0, 50));
  if (model) queryParams.set("model", model.slice(0, 50));
  if (query) queryParams.set("q", query);
  queryParams.set("page", String(page));
  queryParams.set("page_size", String(SKILLS_PAGE_SIZE));

  const navigationParams = new URLSearchParams(queryParams);
  navigationParams.delete("page_size");
  if (skills) {
    navigationParams.delete("kind");
    navigationParams.set("category", "skills");
  } else if (kind === "article") navigationParams.delete("kind");
  if (page === 1) navigationParams.delete("page");
  if (view === "card" || (skills && single(params, "view") === "list")) navigationParams.set("view", view);
  const href = (next: URLSearchParams) => next.size ? base + "?" + next : base;
  if (!skills && requested === "skill") {
    const target = new URLSearchParams({ category: "skills" });
    for (const key of ["q", "tag", "model", "page", "view"]) {
      const value = single(params, key);
      if (value) target.set(key, value);
    }
    redirect(target.size === 1 ? SKILLS_CATEGORY_HREF : TOOLS_PATH + "?" + target);
  }

  const data = await getSkills(queryParams.toString()).catch(() => null);
  const ContentRoot = embedded ? "section" : "main";
  if (!data) return (
    <ContentRoot id={embedded ? undefined : "main-content"} role={embedded ? "region" : undefined}
      aria-label={embedded ? "Skills 技能库" : undefined} className={'shell skills-page' + (embedded ? ' ai-embedded-skills' : '')}>
      <section role="alert" className="ai-content-error">
        <h2>{skills ? "Skills 技能库" : "AI 资讯与教程"}暂时无法读取</h2>
        <p>服务暂时不可用，稍后可重新读取。</p>
        <Link href={skills ? SKILLS_CATEGORY_HREF : NEWS_PATH}>重新读取</Link>
      </section>
    </ContentRoot>
  );
  const { items, total } = data;
  // The API's all_tags covers every kind. Only suggest tags present in this view.
  const allTags = Array.from(new Set([...(tag ? [tag] : []), ...items.flatMap(item => item.tags)])).slice(0, 6);
  const totalPages = getTotalPages(total, SKILLS_PAGE_SIZE);

  const pageHref = (nextPage: number) => {
    const next = new URLSearchParams(navigationParams);
    if (nextPage > 1) next.set("page", String(nextPage));
    else next.delete("page");
    return href(next);
  };

  if (total > 0 && page > totalPages) redirect(pageHref(totalPages));

  const tabHref = (k: string) => {
    const next = new URLSearchParams(navigationParams);
    next.delete("page");
    next.delete("tag");
    next.delete("model");
    if (k !== "article") next.set("kind", k);
    else next.delete("kind");
    return href(next);
  };

  const tagHref = (t: string) => {
    const next = new URLSearchParams(navigationParams);
    next.delete("page");
    if (t === tag) next.delete("tag");
    else next.set("tag", t);
    return href(next);
  };

  const viewHref = (nextView: "card" | "list") => {
    const next = new URLSearchParams(navigationParams);
    if (nextView === "card") next.set("view", "card");
    else next.delete("view");
    return href(next);
  };

  return (
    <ContentRoot id={embedded ? undefined : "main-content"} role={embedded ? "region" : undefined}
      aria-label={embedded ? "Skills 技能库" : undefined} className={'shell skills-page' + (embedded ? ' ai-embedded-skills' : '')}>
      {!embedded && <header className="page-hero">
        <div>
          <h1 className="page-title">{skills ? "Skills 技能库" : "AI 资讯与教程"}</h1>
          <p className="lede">{skills ? "查找开源技能、安装方式和使用示例。" : "读产品动态和使用教程，比较模型在同一任务下的表现。"}</p>
        </div>
        <form action={base} method="GET" className="skills-search search-shell" role="search" aria-label={"搜索" + skillKinds[kind]}>
          {skills && <input type="hidden" name="category" value="skills" />}
          {!skills && navigationParams.has("kind") && <input type="hidden" name="kind" value={kind} />}
          {tag ? <input type="hidden" name="tag" value={tag} /> : null}
          {model ? <input type="hidden" name="model" value={model} /> : null}
          {view === "list" ? <input type="hidden" name="view" value="list" /> : null}
          {view === "card" ? <input type="hidden" name="view" value="card" /> : null}
          <div className="relative flex-1">
            <MagnifyingGlass size={16} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-[color:var(--muted)]" />
            <input
              type="text"
              name="q"
              defaultValue={query}
              maxLength={100}
              key={query}
              placeholder={skills ? "搜索技能或作者" : "搜索" + skillKinds[kind]} aria-label={"搜索" + skillKinds[kind] + "、作者或关键词"}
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
      </header>}

      <div className="skills-toolbar">
        {!embedded && <CatalogScrollNav className="skill-categories" label="资讯与教程分类" activeKey={kind}>
          {NEWS_KINDS.map(value => (
            <Link key={value} href={tabHref(value)} scroll={false} aria-current={kind === value ? "page" : undefined}>
              <span>{skillKinds[value]}</span>
            </Link>
          ))}
        </CatalogScrollNav>}
        <SlidingGroup role="group" ariaLabel="展示方式" className="skill-views" activeKey={view}>
          {(["list", "card"] as const).map(mode => {
            const ModeIcon = mode === "card" ? SquaresFour : ListBullets;
            const label = mode === "card" ? "卡片展示" : "列表展示";
            return (
              <Link key={mode} href={viewHref(mode)} scroll={false} title={label}
                aria-label={label} aria-current={view === mode ? "true" : undefined}>
                <span><ModeIcon size={18} weight={view === mode ? "bold" : "regular"} aria-hidden /></span>
              </Link>
            );
          })}
        </SlidingGroup>
      </div>
      {allTags.length > 0 && (
        <CatalogScrollNav className="skill-tags" label="当前内容标签" activeKey={tag}>
          {allTags.map(t => (
            <Link key={t} href={tagHref(t)} scroll={false} aria-current={t === tag ? "page" : undefined}>
              <span>#{t}</span>
            </Link>
          ))}
        </CatalogScrollNav>
      )}
      <div className="skills-results">
        <h2>{query || model || tag ? "筛选结果" : skills ? "Skills 技能库" : skillKinds[kind]} <span>{total}</span></h2>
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
          <Link href={skills ? SKILLS_CATEGORY_HREF : base + (kind === "pk" || kind === "benchmark" ? "?kind=" + kind : "")} className="text-action">
            查看全部{skills ? "技能" : skillKinds[kind]}
          </Link>
        </div>
      )}
      <PaginationNav page={page} totalPages={totalPages} hrefForPage={pageHref} ariaLabel={skillKinds[kind] + "分页"} />
    </ContentRoot>
  );
}
