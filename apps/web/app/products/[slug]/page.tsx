import type { Metadata } from "next";
import { SITE_URL } from "@/lib/site";
import { permanentRedirect } from "next/navigation";
import { canonicalProductSlug } from "@/lib/catalog";
import { ProductCatalogPage } from "@/components/product-catalog-page";
import { getProductForPage } from "@/lib/api";
import { getProductSeoContent } from "@/lib/product-seo";
import { ensureMetaDescription, formatSeoTitle, formatSeoTitleString } from "@/lib/seo-text";

export const revalidate = 30;

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

export async function generateMetadata({ params, searchParams }: { params: Promise<{ slug: string }>; searchParams: SearchParams }): Promise<Metadata> {
  const [{ slug }, rawParams] = await Promise.all([params, searchParams]);
  const hasParams = Object.keys(rawParams).length > 0;
  const product = await getProductForPage(slug, "comparable=true");
  if (product === "busy") {
    return {
      title: "商品报价",
      alternates: { canonical: `${SITE_URL}/products/${encodeURIComponent(canonicalProductSlug(slug))}` },
      robots: hasParams ? { index: false, follow: false } : undefined,
    };
  }
  if (!product) return { title: "产品不存在", robots: { index: false, follow: true } };
  const seo = getProductSeoContent(product.slug, product.display_name, product.description);
  const canonical = `${SITE_URL}/products/${encodeURIComponent(product.slug)}`;
  const indexable = product.offer_count > 0 && !hasParams;
  const rawTitle = `${product.display_name} 比价｜价格、库存与店铺`;
  const comparableSummary = product.offer_count > 0
    ? `当前收录 ${product.source_count} 家来源店铺共 ${product.offer_count} 条可比公开报价，支持按直充、成品号、期限与质保筛选核对。`
    : "支持按直充、成品号、使用期限、质保范围与更新时间筛选核对最近采集的公开来源报价。";
  const description = ensureMetaDescription(
    seo.metaDescription,
    `比较 ${product.display_name} 的公开报价、现货库存、交付形态、使用期限、质保范围与店铺来源。`,
    comparableSummary,
  );
  return {
    title: formatSeoTitle(rawTitle),
    description,
    alternates: { canonical },
    robots: { index: indexable, follow: !hasParams },
    openGraph: {
      title: formatSeoTitleString(rawTitle),
      description,
      url: canonical,
      type: "website",
    },
    twitter: {
      card: "summary_large_image",
      title: formatSeoTitleString(rawTitle),
      description,
    },
  };
}

export default async function ProductPage({ params, searchParams }: { params: Promise<{ slug: string }>; searchParams: SearchParams }) {
  const [{ slug }, rawParams] = await Promise.all([params, searchParams]);
  const canonicalSlug = canonicalProductSlug(slug);
  if (canonicalSlug !== slug) {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(rawParams)) {
      for (const entry of Array.isArray(value) ? value : value === undefined ? [] : [value]) query.append(key, entry);
    }
    const suffix = query.toString();
    permanentRedirect(`/products/${encodeURIComponent(canonicalSlug)}${suffix ? `?${suffix}` : ""}`);
  }
  return <ProductCatalogPage rawParams={rawParams} productSlug={canonicalSlug} />;
}
