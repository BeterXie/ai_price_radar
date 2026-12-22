import type { Metadata } from "next";
import { SITE_URL } from "@/lib/site";
import Link from "next/link";
import { notFound, permanentRedirect } from "next/navigation";
import { canonicalProductSlug } from "@/lib/catalog";
import { getProduct, getMeta } from "@/lib/api";
import { PageHero } from "@/components/page-shell";
import { offerQuery } from "@/components/product-workspace";
import { OfferGroupTable } from "@/components/offer-table";
import { ProductEvidence } from "@/components/product-evidence";
import { JsonLd, breadcrumbJsonLd } from "@/components/structured-data";
import { getProductEvidenceSources } from "@/lib/product-seo";
import { getProductGuide } from "@/lib/guides/registry";
import { ensureMetaDescription, formatSeoTitle, formatSeoTitleString, isIndexableSourceProduct } from "@/lib/seo-text";

export const dynamic = "force-dynamic";

const DISABLED_SOURCES = new Set(["dujiao_next"]);

// Human-readable overrides per source+slug combination
const PAGE_META: Record<string, Record<string, { title: string; description: string; h1: string }>> = {
  "16688": {
    "chatgpt-access-service": {
      title: "16688 Codex 接码与验证码服务报价",
      description:
        "查看 16688 公开店铺中的 Codex 接码、验证码、短信验证和辅助开通服务报价、库存与来源。",
      h1: "16688 Codex 接码与验证服务",
    },
    "codex-access": {
      title: "16688 Codex 账号与访问报价",
      description:
        "比较 16688 公开店铺中的 Codex 账号、访问服务、库存、交付方式、店铺和更新时间。",
      h1: "16688 Codex 账号与访问",
    },
    "chatgpt-plus": {
      title: "16688 ChatGPT Plus 报价",
      description: "查看 16688 公开店铺中的 ChatGPT Plus 报价、库存、交付方式和最近更新时间。",
      h1: "16688 ChatGPT Plus 报价",
    },
    "claude-pro": {
      title: "16688 Claude Pro 报价",
      description: "查看 16688 公开店铺中的 Claude Pro 报价、库存与来源。",
      h1: "16688 Claude Pro 报价",
    },
    "gemini-advanced": {
      title: "16688 Gemini Advanced 报价",
      description: "查看 16688 公开店铺中的 Gemini Advanced 报价、库存与来源。",
      h1: "16688 Gemini Advanced 报价",
    },
    "grok-super": {
      title: "16688 SuperGrok 报价",
      description: "查看 16688 公开店铺中的 SuperGrok 报价、库存与来源。",
      h1: "16688 SuperGrok 报价",
    },
  },
};

function getPageMeta(source: string, slug: string, productName: string) {
  return (
    PAGE_META[source]?.[slug] ?? {
      title: `${source} ${productName} 报价`,
      description: `查看 ${source} 公开店铺中的 ${productName} 报价、库存、交付方式和最近更新时间。`,
      h1: `${source} ${productName} 报价`,
    }
  );
}

export async function generateMetadata({
  params,
  searchParams,
}: {
  params: Promise<{ source: string; slug: string }>;
  searchParams?: Promise<Record<string, string | string[] | undefined>>;
}): Promise<Metadata> {
  const [{ source, slug }, rawParams] = await Promise.all([
    params,
    searchParams ?? Promise.resolve({} as Record<string, string | string[] | undefined>),
  ]);
  if (DISABLED_SOURCES.has(source)) notFound();
  const canonicalSlug = canonicalProductSlug(slug);
  const product = await getProduct(canonicalSlug, `source_platform=${encodeURIComponent(source)}`);
  const pageMeta = getPageMeta(source, canonicalSlug, product?.display_name ?? canonicalSlug);
  const canonical = `${SITE_URL}/sources/${encodeURIComponent(source)}/products/${encodeURIComponent(canonicalSlug)}`;
  const hasParams = Object.keys(rawParams).length > 0;
  const hasOffers = isIndexableSourceProduct(product?.offer_count);
  const statsClause = product && product.offer_count > 0
    ? `当前收录 ${product.source_count} 家店铺共 ${product.offer_count} 条报价（有货 ${product.in_stock_count} 条），支持按交付方式、期限、质保与更新时间逐项核对。`
    : "支持按交付方式、使用期限、质保条款与现货库存逐项对比，并直达原始店铺页面核验最新价格。";
  const description = ensureMetaDescription(pageMeta.description, pageMeta.description, statsClause);

  return {
    title: formatSeoTitle(pageMeta.title),
    description,
    alternates: { canonical },
    robots: {
      index: hasOffers && !hasParams,
      follow: true,
      googleBot: {
        index: false,
        follow: true,
      },
    },
    openGraph: {
      title: formatSeoTitleString(pageMeta.title),
      description,
      url: canonical,
      type: "website",
    },
  };
}

export default async function SourceProductPage({
  params,
  searchParams,
}: {
  params: Promise<{ source: string; slug: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const [{ source, slug }, rawParams] = await Promise.all([params, searchParams]);
  if (DISABLED_SOURCES.has(source)) notFound();
  const canonicalSlug = canonicalProductSlug(slug);
  if (canonicalSlug !== slug) {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(rawParams)) {
      for (const entry of Array.isArray(value) ? value : value === undefined ? [] : [value]) query.append(key, entry);
    }
    const suffix = query.toString();
    permanentRedirect(`/sources/${encodeURIComponent(source)}/products/${encodeURIComponent(canonicalSlug)}${suffix ? `?${suffix}` : ""}`);
  }

  // Validate source platform exists
  const apiMeta = await getMeta();
  if (!apiMeta.source_platforms.some((p) => p.id === source)) notFound();

  const filterQuery = offerQuery({ ...rawParams, source_platform: source, comparable: rawParams.comparable ?? "false" }).toString();
  const product = await getProduct(canonicalSlug, filterQuery);
  if (!product || product.offer_count === 0) notFound();

  const pageMeta = getPageMeta(source, slug, product.display_name);
  const canonical = `${SITE_URL}/sources/${encodeURIComponent(source)}/products/${encodeURIComponent(slug)}`;
  const productGuide = getProductGuide(product.slug);
  const evidenceSources = getProductEvidenceSources(product.brand, product.official_reference, productGuide?.officialSources);
  const structuredData: Record<string, unknown> = {
    "@context": "https://schema.org",
    "@type": "Product",
    "@id": `${canonical}#product`,
    name: product.display_name,
    description: pageMeta.description,
    url: canonical,
    mainEntityOfPage: canonical,
    inLanguage: "zh-CN",
    isPartOf: { "@id": `${SITE_URL}/#website` },
    brand: { "@type": "Brand", name: product.brand },
    citation: evidenceSources.map((sourceItem) => ({
      "@type": "WebPage",
      "@id": sourceItem.url,
      name: sourceItem.title,
      url: sourceItem.url,
      publisher: { "@type": "Organization", name: sourceItem.publisher },
    })),
  };
  if (product.lowest_price && product.trusted_offer_count > 0) {
    structuredData.offers = {
      "@type": "AggregateOffer",
      priceCurrency: product.price_currency,
      lowPrice: product.lowest_price,
      highPrice: product.highest_price || product.lowest_price,
      offerCount: product.trusted_offer_count,
      availability: product.in_stock_count > 0 ? "https://schema.org/InStock" : "https://schema.org/OutOfStock",
      url: canonical,
    };
  }

  return (
    <main id="main-content" className="shell">
      <JsonLd data={structuredData} />
      {/* Breadcrumb */}
      <nav aria-label="breadcrumb" className="text-sm text-black/40 mb-4 flex gap-1.5">
        <Link href="/" className="hover:text-black">首页</Link>
        <span>/</span>
        <Link href="/sources" className="hover:text-black">来源平台</Link>
        <span>/</span>
        <Link href={`/sources/${encodeURIComponent(source)}`} className="hover:text-black">{source}</Link>
        <span>/</span>
        <span className="text-black/70">{product.display_name}</span>
      </nav>

      <PageHero
        eyebrow={`${source} · ${product.display_name}`}
        title={pageMeta.h1}
      />

      {/* Stats */}
      <section aria-labelledby="source-product-stats-title" className="mt-6 grid grid-cols-3 gap-4 rounded-xl border border-black/10 p-5">
        <h2 id="source-product-stats-title" className="sr-only">来源产品数据概况</h2>
        <div>
          <p className="text-2xl font-semibold">{product.offer_count}</p>
          <p className="text-xs text-black/50 mt-1">当前报价数</p>
        </div>
        <div>
          <p className="text-2xl font-semibold">{product.in_stock_count}</p>
          <p className="text-xs text-black/50 mt-1">有货数</p>
        </div>
        <div>
          <p className="text-2xl font-semibold">{product.source_count}</p>
          <p className="text-xs text-black/50 mt-1">涉及店铺</p>
        </div>
      </section>

      {/* Offers */}
      <ProductEvidence sources={evidenceSources} />

      <section className="mt-8" aria-labelledby="source-product-offers-title">
        <h2 id="source-product-offers-title" className="sr-only">当前报价</h2>
        <OfferGroupTable
          groups={product.offer_groups}
          productSlug={product.slug}
          totalCount={product.offer_group_count}
          snapshotId={product.snapshot_id}
          filterQuery={filterQuery}
        />
      </section>

      {/* Back links */}
      <section className="mt-10 flex gap-4 text-sm">
        <Link href={`/products/${encodeURIComponent(slug)}`} className="underline text-black/60 hover:text-black">
          查看全平台 {product.display_name} 报价
        </Link>
        <Link href={`/sources/${encodeURIComponent(source)}`} className="underline text-black/60 hover:text-black">
          返回 {source} 来源总览
        </Link>
      </section>
    </main>
  );
}
