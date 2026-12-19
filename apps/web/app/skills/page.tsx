import type { Metadata } from "next";
import { ContentIndex, type ContentParams } from "@/components/skills/content-index";
import { NEWS_PATH } from "@/lib/mobile-tabbar";
import { SITE_URL } from "@/lib/site";

export const dynamic = "force-dynamic";
type Props = { searchParams: Promise<ContentParams> };

export async function generateMetadata({ searchParams }: Props): Promise<Metadata> {
  const title = "AI 资讯与教程｜产品动态、降智检测与模型 PK";
  const description = "阅读 AI 产品更新、订阅价格动态和工具使用教程。查看降智检测与模型 PK 的实测案例，对照相同提示词下不同模型生成的画面、动作和细节。";
  const url = SITE_URL + NEWS_PATH;
  return {
    title, description, alternates: { canonical: url },
    robots: { index: !Object.keys(await searchParams).length, follow: true },
    openGraph: { title, description, url, type: "website" },
  };
}

export default async function NewsPage({ searchParams }: Props) {
  return <ContentIndex params={await searchParams} />;
}
