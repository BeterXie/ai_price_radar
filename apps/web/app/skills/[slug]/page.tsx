import type { Metadata } from "next";
import { SITE_URL } from "@/lib/site";
import { notFound } from "next/navigation";
import { getSkillDetail } from "@/lib/api";
import { SkillDetailView } from "@/components/skills/skill-detail-view";
import { JsonLd, breadcrumbJsonLd } from "@/components/structured-data";
import { skillImage, skillJsonLd } from "@/lib/skill-seo";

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
      title: "技能不存在 - AI 技能实验室",
      robots: { index: false, follow: true },
    };
  }

  const canonical = `${SITE_URL}/skills/${encodeURIComponent(skill.slug)}`;
  return {
    title: `${skill.title} - AI 技能实验室`,
    description: skill.summary || skill.subtitle,
    other: { "article-slug": skill.slug, "article-revision": skill.updated_at },
    alternates: { canonical },
    openGraph: {
      title: `${skill.title} - AI 技能实验室`,
      description: skill.summary || skill.subtitle,
      url: canonical,
      type: "article",
      publishedTime: skill.created_at,
      modifiedTime: skill.updated_at,
      authors: skill.author_name ? [skill.author_name] : undefined,
      images: [skillImage(skill)],
    },
    twitter: {
      card: "summary_large_image",
      title: `${skill.title} - AI 技能实验室`,
      description: skill.summary || skill.subtitle,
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

  return <>
    <JsonLd data={[skillJsonLd(skill), breadcrumbJsonLd([
      { name: "首页", path: "/" }, { name: "技能与文章", path: "/skills" },
      { name: skill.title, path: `/skills/${skill.slug}` },
    ])]} />
    <SkillDetailView skill={skill} />
  </>;
}
