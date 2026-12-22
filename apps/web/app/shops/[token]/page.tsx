import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { Calendar, Clock, Eye, Fire, ShieldCheck } from "@phosphor-icons/react/ssr";
import { OfferTable } from "@/components/offer-table";
import { PageHero, SectionIntro } from "@/components/page-shell";
import { ShopVisitButton } from "@/components/shop-visit-button";
import { ShopSignalsPanel } from "@/components/shop-signals";
import { JsonLd, breadcrumbJsonLd } from "@/components/structured-data";
import { getShop } from "@/lib/api";
import { exactTime, relativeTime } from "@/lib/format";
import { getTotalPages, PaginationNav, parsePage } from "@/components/pagination-nav";
import { SITE_URL } from "@/lib/site";
import { ensureMetaDescription, formatSeoTitle, formatSeoTitleString } from "@/lib/seo-text";

export const dynamic = "force-dynamic";

const SHOP_OFFER_PAGE_SIZE = 30;
type ShopPageProps = {
  params: Promise<{ token: string }>;
  searchParams: Promise<{ page?: string }>;
};

function loadShopPage(token: string, page: number) {
  return getShop(token, `offer_limit=${SHOP_OFFER_PAGE_SIZE}&offer_offset=${(page - 1) * SHOP_OFFER_PAGE_SIZE}`);
}

export async function generateMetadata({ params, searchParams }: ShopPageProps): Promise<Metadata> {
  const { token } = await params;
  const rawPage = (await searchParams).page;
  const page = parsePage(rawPage, SHOP_OFFER_PAGE_SIZE);
  const hasPageParam = rawPage !== undefined;
  const shop = await loadShopPage(token, page);

  if (!shop) {
    return {
      title: "店铺不存在",
      robots: { index: false, follow: true },
    };
  }

  const canonical = `${SITE_URL}/shops/${encodeURIComponent(shop.token)}`;
  const maxFeaturedProducts = 3;
  const featuredProducts = shop.products.slice(0, maxFeaturedProducts).map((item) => item.display_name).join("、");
  const productSuffix = shop.products.length > maxFeaturedProducts ? " 等" : "";
  const productClause = featuredProducts ? `，涵盖 ${featuredProducts}${productSuffix}` : "";
  const description = ensureMetaDescription(
    `查看 ${shop.name} 在 ${shop.source_platform_label} 公开收录的 ${shop.offer_count} 条 AI 商品报价${productClause}，核对当前价格、库存、交付形态、质保条款、更新时间与原始来源链接。`,
  );
  const rawTitle = `${shop.name}｜${shop.source_platform_label} AI 商品报价`;

  return {
    title: formatSeoTitle(rawTitle),
    description,
    alternates: { canonical },
    robots: {
      index: shop.offer_count > 0 && !hasPageParam && page === 1,
      follow: true,
      googleBot: {
        index: false,
        follow: true,
      },
    },
    openGraph: {
      title: formatSeoTitleString(rawTitle),
      description,
      url: canonical,
      type: "website",
    },
  };
}

export default async function ShopPage({ params, searchParams }: ShopPageProps) {
  const { token } = await params;
  const page = parsePage((await searchParams).page, SHOP_OFFER_PAGE_SIZE);
  const shop = await loadShopPage(token, page);
  if (!shop) notFound();
  const totalPages = getTotalPages(shop.offer_count, SHOP_OFFER_PAGE_SIZE);
  if (page > totalPages) {
    const basePath = `/shops/${encodeURIComponent(shop.token)}`;
    redirect(totalPages > 1 ? `${basePath}?page=${totalPages}` : basePath);
  }
  const lastSeen = new Date(shop.last_seen_at || shop.last_success_at || shop.first_seen_at).getTime();
  const observedDays = Math.max(1, Math.floor((lastSeen - new Date(shop.first_seen_at).getTime()) / 86_400_000) + 1);
  const canonical = `${SITE_URL}/shops/${encodeURIComponent(shop.token)}`;
  const structuredData = [
    breadcrumbJsonLd([
      { name: "首页", path: "/" },
      { name: "来源店铺", path: "/shops" },
      { name: shop.name, path: canonical.replace(SITE_URL, "") },
    ]),
    {
      "@context": "https://schema.org",
      "@type": "WebPage",
      "@id": canonical,
      url: canonical,
      name: `${shop.name}｜${shop.source_platform_label} AI 商品报价`,
      description: `查看 ${shop.name} 在 ${shop.source_platform_label} 的 AI 商品公开报价、库存、交付方式、更新时间和原始来源。`,
      inLanguage: "zh-CN",
      isPartOf: { "@id": `${SITE_URL}/#website` },
      about: {
        "@type": "Thing",
        name: `${shop.source_platform_label} 公开店铺来源`,
      },
    },
    ...(shop.products.length > 0
      ? [
          {
            "@context": "https://schema.org",
            "@type": "ItemList",
            "@id": `${canonical}#products`,
            name: `${shop.name} 相关标准产品`,
            numberOfItems: shop.products.length,
            itemListElement: shop.products.map((product, index) => ({
              "@type": "ListItem",
              position: index + 1,
              name: product.display_name,
              url: `${SITE_URL}/products/${encodeURIComponent(product.slug)}`,
            })),
          },
        ]
      : []),
  ];

  return (
    <main id="main-content" className="shell" data-vds-schema="v3.1" data-vds-layer="field" data-vds-action="source-identity health-context observed-offers outbound-verification">
      <JsonLd data={structuredData} />
      <PageHero
        eyebrow={`公开来源 · ${shop.source_platform_label}`}
        title={shop.name}
        description={shop.description ? shop.description : undefined}
        compact
        meta={
          <>
            <span>来源编号：{shop.token}</span>
            <span>采集方式：{shop.source_kind_label}</span>
            <span className="flex items-center gap-1.5 font-medium text-amber-700">
              <Fire size={17} weight="fill" className="text-amber-500" />
              当日总点击：{shop.today_clicks || 0} 次
            </span>
            <span className="flex items-center gap-1.5 font-medium text-black/70">
              <Eye size={17} />
              累计总点击：{shop.total_clicks || 0} 次
            </span>
            {shop.trust_signals ? null : <span className="flex items-center gap-2"><Calendar size={17} />已收录 {observedDays} 天</span>}
            <span className="flex items-center gap-2"><Clock size={17} />最近成功更新：{relativeTime(shop.last_success_at)}</span>
            <span>最近观测：{exactTime(shop.last_seen_at)}</span>
          </>
        }
        actions={<ShopVisitButton shopToken={shop.token} sourceUrl={shop.source_url} shopName={shop.name} />}
      />
      <section className="evidence-callout mt-6">
        <div className="flex items-center gap-3"><ShieldCheck size={22} /><div><p className="text-sm font-semibold">来源更新状态：{shop.source_health.score} / 100 · {shop.source_health.label}</p><p className="mt-1 text-xs leading-5 text-black/50">{shop.source_health.reasons.join("；")}。这里只说明页面能否正常更新，不代表商家信誉或交易安全。</p></div></div>
      </section>
      {shop.trust_signals ? <ShopSignalsPanel signals={shop.trust_signals} /> : null}
      {shop.products.length > 0 && (
        <section className="py-10" aria-labelledby="shop-products-title">
          <SectionIntro
            eyebrow="标准产品"
            title={`相关标准产品 · ${shop.products.length}`}
            description="从店铺当前公开报价映射到稳定的标准产品页，方便继续核对不同来源的价格。"
          />
          <div className="mt-4 flex flex-wrap gap-2">
            {shop.products.map((product) => (
              <Link
                key={product.slug}
                prefetch={false}
                href={`/products/${encodeURIComponent(product.slug)}`}
                className="rounded-full border border-black/15 px-3 py-1.5 text-sm hover:border-black/40 transition-colors"
              >
                {product.display_name}
                <span className="ml-1.5 text-xs text-black/40">{product.offer_count} 条报价</span>
              </Link>
            ))}
          </div>
        </section>
      )}
      <section className="py-12">
        <SectionIntro eyebrow="当前报价" title={`当前公开报价 · ${shop.offer_count}`} description="点开每条报价可核对交付、来源、原文与更新时间。" />
        <div className="mt-6"><OfferTable offers={shop.offers} /></div>
        <PaginationNav
          page={page}
          totalPages={totalPages}
          hrefForPage={(nextPage) => {
            const basePath = `/shops/${encodeURIComponent(shop.token)}`;
            return nextPage > 1 ? `${basePath}?page=${nextPage}` : basePath;
          }}
          ariaLabel={`${shop.name} 报价分页`}
        />
      </section>
    </main>
  );
}
