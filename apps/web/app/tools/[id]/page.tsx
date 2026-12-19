import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { ArrowLeft, ArrowUpRight, ArrowsDownUp, CaretRight, CheckCircle } from "@phosphor-icons/react/ssr";
import { SharePageButton } from "@/components/share-page-button";
import { breadcrumbJsonLd, JsonLd } from "@/components/structured-data";
import { TOOL_GUIDES } from "@/lib/ai-tool-guides";
import { AI_TOOLS, toolPath } from "@/lib/ai-tools";
import { IS_PRIMARY_SITE } from "@/lib/brands";
import { brandCatalogPath } from "@/lib/catalog";
import { TOOLS_PATH } from "@/lib/mobile-tabbar";
import { SITE_URL } from "@/lib/site";
import { ToolMark } from "../tool-mark";
import { CopyExample } from "./copy-example";
import "../tools.css";

type Props = { params: Promise<{ id: string }> };

export function generateStaticParams() {
  return IS_PRIMARY_SITE ? AI_TOOLS.map(({ id }) => ({ id })) : [];
}

function getTool(id: string) {
  const tool = AI_TOOLS.find(item => item.id === id);
  if (!IS_PRIMARY_SITE || !tool) notFound();
  return tool;
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const tool = getTool((await params).id);
  const guide = TOOL_GUIDES[tool.id];
  const title = tool.name + " 使用指南｜" + tool.summary;
  const description = guide.intro + "跟着示例" + guide.task + "，了解使用方法和选购要点。";
  const url = SITE_URL + toolPath(tool.id);
  return {
    title, description, alternates: { canonical: url },
    openGraph: { title, description, url, type: "article" },
  };
}

export default async function ToolPage({ params }: Props) {
  const tool = getTool((await params).id);
  const guide = TOOL_GUIDES[tool.id];
  const path = toolPath(tool.id);
  const domain = new URL(tool.url).hostname.replace(/^www\./, "");
  const related = AI_TOOLS.filter(item => item.category === tool.category && item.id !== tool.id).slice(0, 3);

  return (
    <main id="main-content" className="shell ai-guide">
      <JsonLd data={breadcrumbJsonLd([
        { name: "首页", path: "/" }, { name: "AI 工具", path: TOOLS_PATH }, { name: tool.name, path },
      ])} />
      <div className="skill-detail-toolbar">
        <Link href={TOOLS_PATH} prefetch={false} className="inline-flex items-center gap-1.5">
          <ArrowLeft size={16} aria-hidden />返回 AI 工具
        </Link>
        <SharePageButton path={path} />
      </div>
      <header className="ai-guide-heading">
        <ToolMark tool={tool} />
        <div>
          <p>{tool.category}</p>
          <h1 className="page-title">{tool.name}</h1>
        </div>
        <div className="ai-guide-actions">
          <a className="button-primary" href={tool.url} target="_blank" rel="noopener noreferrer"
            aria-label={"打开 " + tool.name + " 官网（新标签页打开）"}>
            打开官网<ArrowUpRight size={17} aria-hidden />
          </a>
          {tool.brand && <Link className="button-secondary" prefetch={false} href={brandCatalogPath(tool.brand)}>
            <ArrowsDownUp size={17} aria-hidden />查报价
          </Link>}
        </div>
      </header>
      <div className="ai-guide-body">
        <article>
          <p className="ai-intro">{guide.intro}</p>
          <section aria-labelledby="sample-task">
            <h2 id="sample-task">{guide.task}</h2>
            <p>{guide.start}</p>
            <div className="ai-example">
              <div><h3>试用示例</h3><CopyExample text={guide.example} /></div>
              <p>{guide.example}</p>
            </div>
            <h3 className="ai-check"><CheckCircle size={19} aria-hidden />怎么检查结果</h3>
            <p>{guide.check}</p>
          </section>
          <section aria-labelledby="before-paying">
            <h2 id="before-paying">付费前看什么</h2>
            <p>{guide.decision}</p>
          </section>
        </article>
        <aside aria-label="更多工具">
          <h2>同类工具</h2>
          {related.map(item => (
            <Link href={toolPath(item.id)} prefetch={false} key={item.id}>
              <ToolMark tool={item} />
              <span><strong>{item.name}</strong><small>{item.summary}</small></span>
              <CaretRight size={15} aria-hidden />
            </Link>
          ))}
          <p>产品官网</p>
          <a href={tool.url} target="_blank" rel="noopener noreferrer">{domain}<ArrowUpRight size={15} aria-hidden /></a>
        </aside>
      </div>
    </main>
  );
}
