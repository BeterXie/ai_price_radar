import type { Metadata } from "next";
import { RelayCatalogPage } from "@/components/relay-catalog-page";
import type { RawSearchParams } from "@/components/product-workspace";
import { SITE_URL } from "@/lib/site";
import { BRAND } from "@/lib/brands";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "AI 服务｜模型 API、计费方式与接入入口",
  description: "查找适合编程工具与应用的 AI API 服务，比较中转站的模型覆盖、计费方式、可用性和真实接口采样。收录不构成推荐或担保。",
  alternates: { canonical: `${SITE_URL}/relays` },
  openGraph: {
    title: `AI 服务 · ${BRAND.name}`,
    description: "公开 AI API 中转站的模型覆盖、计费方式与真实接口检测结果。",
    url: `${SITE_URL}/relays`,
    type: "website",
  },
};

export default async function RelaysPage({ searchParams }: { searchParams: Promise<RawSearchParams> }) {
  return <RelayCatalogPage rawParams={await searchParams} basePath="/relays" />;
}
