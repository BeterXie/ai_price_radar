import type { Metadata } from "next";
import { SITE_URL } from "@/lib/site";
import { IS_PRIMARY_SITE } from "@/lib/brands";
import { permanentRedirect } from "next/navigation";
import { ProductCatalogPage } from "@/components/product-catalog-page";
import { getProductForPage } from "@/lib/api";
import { getProductSeoContent } from "@/lib/product-seo";
import { BRAND_TABS, type BrandName, brandCatalogPath, canonicalProductSlug, STANDALONE_PRODUCTS } from "@/lib/catalog";

export const dynamic = "force-dynamic";

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

function lastValue(value: string | string[] | undefined) {
  return Array.isArray(value) ? value.at(-1) || "" : value || "";
}

export async function generateMetadata({ searchParams }: { searchParams: SearchParams }): Promise<Metadata> {
  const params = await searchParams;
  const standalone = STANDALONE_PRODUCTS.find((item) => item.label === (lastValue(params.brand) || lastValue(params.platform)));
  const slug = lastValue(params.product) || standalone?.slug || "";
  if (slug) {
    const product = await getProductForPage(slug, "comparable=true");
    if (product === "busy") {
      return {
        title: "商品报价",
        alternates: { canonical: `${SITE_URL}/products/${encodeURIComponent(canonicalProductSlug(slug))}` },
        robots: { index: false, follow: true },
      };
    }
    if (!product) return { title: "产品不存在", robots: { index: false, follow: true } };
    const seo = getProductSeoContent(product.slug, product.display_name, product.description);
    const canonical = `${SITE_URL}/products/${encodeURIComponent(product.slug)}`;
    return {
      title: `${product.display_name}价格对比`,
      description: seo.metaDescription,
      alternates: { canonical },
      robots: { index: false, follow: true },
      openGraph: { title: `${product.display_name}价格对比`, description: seo.metaDescription, url: canonical, type: "website" },
    };
  }
  if ((lastValue(params.brand) || lastValue(params.platform)) === "中转站") {
    return {
      title: "API 中转站目录",
      description: "查看已收录 API 中转站的模型、计费方式、可用性和接口检测结果。",
      alternates: { canonical: `${SITE_URL}/relays` },
      robots: { index: false, follow: true },
    };
  }
  return {
    title: "AI 订阅比价｜全部商品报价",
    description: "浏览 ChatGPT、Claude、Gemini、Grok、Cursor 与 X Premium 全部公开商品报价，按直充、成品账号、期限、质保与来源平台筛选对比最近采集的报价与库存。",
    alternates: { canonical: IS_PRIMARY_SITE ? `${SITE_URL}/products` : SITE_URL },
    robots: Object.keys(params).length ? { index: false, follow: false } : { index: true, follow: true },
    openGraph: {
      title: "全部 AI 商品报价",
      description: "浏览主流 AI 账号、订阅、充值与 API 服务的公开报价、库存与店铺来源。",
      url: `${SITE_URL}/products`,
      type: "website",
    },
  };
}

export default async function ProductsPage({ searchParams }: { searchParams: SearchParams }) {
  const params = await searchParams;
  const slug = canonicalProductSlug(lastValue(params.product));
  const standalone = STANDALONE_PRODUCTS.find((item) => item.label === (lastValue(params.brand) || lastValue(params.platform)));
  if (!slug && standalone) {
    const query = new URLSearchParams();
    for (const [key, rawValue] of Object.entries(params)) {
      if (["brand", "platform", "product"].includes(key)) continue;
      const value = lastValue(rawValue);
      if (value) query.set(key, value);
    }
    const suffix = query.toString();
    permanentRedirect(`/products/${encodeURIComponent(standalone.slug)}${suffix ? `?${suffix}` : ""}`);
  }
  if (slug) {
    const query = new URLSearchParams();
    for (const [key, rawValue] of Object.entries(params)) {
      if (["platform", "product"].includes(key)) continue;
      for (const value of Array.isArray(rawValue) ? rawValue : rawValue === undefined ? [] : [rawValue]) query.append(key, value);
    }
    const suffix = query.toString();
    permanentRedirect(`/products/${encodeURIComponent(slug)}${suffix ? `?${suffix}` : ""}`);
  }
  const brand = lastValue(params.brand) || lastValue(params.platform);
  if (BRAND_TABS.includes(brand as BrandName)) {
    const query = new URLSearchParams();
    for (const [key, rawValue] of Object.entries(params)) {
      if (["brand", "platform"].includes(key)) continue;
      for (const value of Array.isArray(rawValue) ? rawValue : rawValue === undefined ? [] : [rawValue]) query.append(key, value);
    }
    const suffix = query.toString();
    permanentRedirect(`${brandCatalogPath(brand)}${suffix ? `?${suffix}` : ""}`);
  }
  return <ProductCatalogPage rawParams={params} />;
}
