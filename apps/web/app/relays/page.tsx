import type { Metadata } from "next";
import { RelayCatalogPage } from "@/components/relay-catalog-page";
import type { RawSearchParams } from "@/components/product-workspace";
import { SITE_URL } from "@/lib/site";
import { BRAND, IS_PRIMARY_SITE } from "@/lib/brands";
import { getRelaySnapshot } from "@/lib/relay-snapshot";

export const revalidate = 60;

const metadata: Metadata = {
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

export async function generateMetadata(): Promise<Metadata> {
  if (!IS_PRIMARY_SITE) return metadata;
  const snapshot = await getRelaySnapshot();
  return { ...metadata, other: { "relay-snapshot-revision": snapshot?.revision ?? "unavailable" } };
}

export default async function RelaysPage({ searchParams }: { searchParams: Promise<RawSearchParams> }) {
  // The primary page is identical for visitors; view selection is a local UI
  // preference. Reading searchParams here would opt the route out of ISR.
  return <RelayCatalogPage rawParams={IS_PRIMARY_SITE ? {} : await searchParams} basePath="/relays" />;
}
