import type { Metadata } from "next";
import { SITE_URL } from "@/lib/site";
import { BRAND } from "@/lib/brands";
import Link from "next/link";
import { getMeta } from "@/lib/api";
import { PageHero } from "@/components/page-shell";
import { JsonLd, breadcrumbJsonLd } from "@/components/structured-data";

export const dynamic = "force-dynamic";

const DISABLED_SOURCES = new Set(["dujiao_next"]);

export const metadata: Metadata = {
  title: "来源平台",
  description: `浏览 ${BRAND.name} 已接入的公开 AI 商品来源平台目录，可从此处进入各平台详情页查看对应店铺列表、热门标准产品与最近采集的报价更新时间。`,
  alternates: { canonical: `${SITE_URL}/sources` },
  robots: {
    index: true,
    follow: true,
    googleBot: {
      index: false,
      follow: true,
    },
  },
};

export default async function SourcesPage() {
  const meta = await getMeta();
  const platforms = meta.source_platforms.filter((p) => !DISABLED_SOURCES.has(p.id));
  const canonical = `${SITE_URL}/sources`;
  const structuredData = [
    breadcrumbJsonLd([
      { name: "首页", path: "/" },
      { name: "来源平台", path: "/sources" },
    ]),
    {
      "@context": "https://schema.org",
      "@type": "CollectionPage",
      "@id": canonical,
      url: canonical,
      name: "来源平台",
      description: `${BRAND.name} 收录的公开 AI 商品来源平台。`,
      isPartOf: { "@id": `${SITE_URL}/#website` },
      mainEntity: {
        "@type": "ItemList",
        numberOfItems: platforms.length,
        itemListElement: platforms.map((platform, index) => ({
          "@type": "ListItem",
          position: index + 1,
          name: platform.label,
          url: `${SITE_URL}/sources/${encodeURIComponent(platform.id)}`,
        })),
      },
    },
  ];

  return (
    <main id="main-content" className="shell">
      <JsonLd data={structuredData} />
      <PageHero
        eyebrow="数据来源"
        title="来源平台"
        description={`${BRAND.name} 展示以下公开平台的 AI 商品报价信息。`}
      />

      <section aria-labelledby="source-platforms-title" className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <h2 id="source-platforms-title" className="sr-only">收录的来源平台</h2>
        {platforms.map((platform) => (
          <Link
            key={platform.id}
            prefetch={false}
            href={`/sources/${encodeURIComponent(platform.id)}`}
            className="rounded-xl border border-black/10 p-5 hover:border-black/30 transition-colors"
          >
            <p className="font-semibold">{platform.label}</p>
            <p className="mt-1 text-xs text-black/40">{platform.id}</p>
            <p className="mt-3 text-sm text-black/60 hover:text-black">查看该平台报价 →</p>
          </Link>
        ))}
      </section>
    </main>
  );
}
