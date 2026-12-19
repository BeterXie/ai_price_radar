import type { Metadata } from "next";
import { redirect } from "next/navigation";
import type { ContentParams } from "@/components/skills/content-index";
import { SKILLS_CATEGORY_HREF, TOOLS_PATH } from "@/lib/mobile-tabbar";

export const dynamic = "force-dynamic";
type Props = { searchParams: Promise<ContentParams> };

export async function generateMetadata({ searchParams }: Props): Promise<Metadata> {
  await searchParams;
  return {
    title: "Skills 技能库｜AI 工具",
    description: "浏览社区发布的 AI Agent Skills，按关键词、作者或标签查找设计、开发与办公技能，查看适用模型、开源仓库、安装命令和使用示例。",
    alternates: { canonical: SKILLS_CATEGORY_HREF },
    robots: { index: false, follow: true },
  };
}

export default async function SkillsPage({ searchParams }: Props) {
  const params = await searchParams;
  const target = new URLSearchParams({ category: "skills" });
  for (const key of ["q", "tag", "model", "page", "view"]) {
    const raw = params[key];
    const value = Array.isArray(raw) ? raw.at(-1) : raw;
    if (typeof value === "string") target.set(key, value);
  }
  redirect(target.size === 1 ? SKILLS_CATEGORY_HREF : TOOLS_PATH + "?" + target);
}
