import type { Metadata } from "next";
import { SITE_URL } from "@/lib/site";
import { notFound } from "next/navigation";
import { getSkillDetail } from "@/lib/api";
import { SkillDetailView } from "@/components/skills/skill-detail-view";
import { JsonLd, breadcrumbJsonLd } from "@/components/structured-data";
import { skillImage, skillJsonLd } from "@/lib/skill-seo";
import { contentParent } from "@/lib/skill-kinds";
import { ensureMetaDescription, formatSeoTitle, formatSeoTitleString } from "@/lib/seo-text";

export const revalidate = 60;
export const dynamicParams = true;
export function generateStaticParams() { return []; }

type Props = {
  params: Promise<{ slug: string }>;
};

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { slug } = await params;
  const skill = await getSkillDetail(slug);
  if (!skill) {
    return {
      title: "内容不存在",
      robots: { index: false, follow: true },
    };
  }

  const canonical = `${SITE_URL}/skills/${encodeURIComponent(skill.slug)}`;
  const description = ensureMetaDescription(
    skill.summary || skill.subtitle,
    `阅读 ${skill.title} 的完整内容、实测记录与实用技巧说明。`,
    "查看完整正文、实测数据与相关 AI 订阅比价信息。",
  );
  const ogTitle = formatSeoTitleString(skill.title);
  return {
    title: formatSeoTitle(skill.title),
    description,
    other: { "article-slug": skill.slug, "article-revision": skill.updated_at },
    alternates: { canonical },
    openGraph: {
      title: ogTitle,
      description,
      url: canonical,
      type: "article",
      publishedTime: skill.created_at,
      modifiedTime: skill.updated_at,
      authors: skill.author_name ? [skill.author_name] : undefined,
      images: [skillImage(skill)],
    },
    twitter: {
      card: "summary_large_image",
      title: ogTitle,
      description,
      images: [skillImage(skill)],
    },
  };
}

export default async function SkillDetailPage({ params }: Props) {
  const { slug } = await params;
  const skill = await getSkillDetail(slug);

  if (!skill) {
    notFound();
  }

  const ancestors = [{ name: "首页", path: "/" }];
  if (skill.kind === "skill") ancestors.push({ name: "AI 工具", path: "/tools" });
  if (skill.kind === "benchmark" || skill.kind === "pk") {
    ancestors.push({ name: "AI 资讯与教程", path: "/skills" });
  }
  ancestors.push(contentParent(skill.kind));

  return <>
    <JsonLd data={[skillJsonLd(skill), breadcrumbJsonLd([
      ...ancestors,
      { name: skill.title, path: `/skills/${skill.slug}` },
    ])]} />
    <SkillDetailView skill={skill} />
  </>;
}
