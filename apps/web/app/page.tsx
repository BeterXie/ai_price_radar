import type { Metadata } from "next";
import { Suspense } from "react";
import Link from "next/link";
import { CaretRight, SquaresFour } from "@phosphor-icons/react/ssr";
import { SponsorShowcase } from "@/components/sponsor-showcase";
import { HomeBanner } from "@/components/home-banner";
import { SearchBox } from "@/components/search-box";
import { CurrentQuotes, PriceSpotlight } from "@/components/home-quotes";
import { AppMark, PlatformIcon } from "@/components/platform-icon";
import { LiquidGlassLayers } from "@/components/motion/liquid-glass";
import { getHomeBanners, getProducts } from "@/lib/api";
import { productDisplayName } from "@/lib/product-identity";
import { BRAND_TABS, AUXILIARY_CATEGORIES, brandCatalogPath } from "@/lib/catalog";
import { exactTime, relativeTime } from "@/lib/format";
import { SITE_URL } from "@/lib/site";
import { BRAND, IS_PRIMARY_SITE } from "@/lib/brands";
import { ProductCatalogPage } from "@/components/product-catalog-page";

export const dynamic = "force-dynamic";
const homeTitle = IS_PRIMARY_SITE ? "AI 订阅比价｜ChatGPT、Claude、Gemini 价格对比" : BRAND.name + "｜" + BRAND.tagline;

export const metadata: Metadata = {
  title: homeTitle,
  description: "实时汇总 ChatGPT Plus、Claude Pro、Gemini、Grok、Cursor 等主流 AI 订阅与账号的公开报价，支持按直充、成品号、期限与质保筛选比较价格、库存与来源店铺。",
  alternates: { canonical: SITE_URL },
  openGraph: {
    title: homeTitle,
    description: "实时汇总 ChatGPT、Claude、Gemini、Grok 等主流 AI 订阅与账号公开报价，比较价格、库存、交付方式与更新时间。",
    url: SITE_URL,
    siteName: BRAND.name,
    locale: "zh_CN",
    type: "website",
  },
  twitter: {
    card: "summary_large_image",
    title: homeTitle,
    description: "实时汇总主流 AI 订阅与账号的公开价格、库存、交付方式和更新时间。",
  },
};

export default async function HomePage() {
  if (!IS_PRIMARY_SITE) return <StandaloneBrandHome />;
  const [data, banners] = await Promise.all([getProducts("sort=quality"), getHomeBanners()]);
  const products = data.items.map(({ slug, brand, display_name, subtitle, price_currency, lowest_price, source_count, in_stock_count, last_updated_at }) => ({
    slug, brand, display_name: productDisplayName(slug, display_name), subtitle, price_currency,
    lowest_price, source_count, in_stock_count, last_updated_at,
  }));
  const now = Date.now();

  return (
    <main id="main-content" className="home-page">
      {banners.enabled && banners.items.length > 0 && <div className="home-banner-placement shell"><HomeBanner data={banners} /></div>}
      <header className="home-toolbar shell">
        <div>
          <h1>AI 订阅比价</h1>
          <p className="home-snapshot">
            <span>{data.offer_count.toLocaleString("zh-CN")} 条报价</span>
            <span>{data.in_stock_count.toLocaleString("zh-CN")} 条有货</span>
            <time dateTime={data.snapshot_at || undefined} title={exactTime(data.snapshot_at)}>
              {data.snapshot_at ? `${relativeTime(data.snapshot_at, now)}更新` : "暂无更新时间"}
            </time>
          </p>
        </div>
        <SearchBox placeholder="搜索商品、品牌或店铺" mobilePlaceholder="搜索商品或店铺" suggestions={products.map(p => ({ name: p.display_name, slug: p.slug, brand: p.brand }))} />
      </header>

      <div className="home-overview shell">
        <PriceSpotlight products={products} />
        <nav className="home-brands" aria-label="按品牌或商品查看报价">
          <div className="home-brands-heading">
            <h2>按品牌浏览</h2>
            <button type="button" popoverTarget="home-categories" className="text-action">
              更多分类<SquaresFour size={17} aria-hidden="true" />
            </button>
            <div id="home-categories" popover="auto" aria-label="更多分类">
              <LiquidGlassLayers variant="regular" cornerRadius={18} />
              <div className="lg-scroll-body">
                {AUXILIARY_CATEGORIES.map(brand => (
                  <Link key={brand} prefetch={false} href={brandCatalogPath(brand)} rel="nofollow">
                    <PlatformIcon platform={brand} size={20} />{brand}
                  </Link>
                ))}
              </div>
            </div>
          </div>
          <div className="home-brands-grid">
            {BRAND_TABS.map(brand => (
              <Link key={brand} href={brandCatalogPath(brand)} prefetch={false}>
                <AppMark platform={brand} />
                <span>{brand}</span>
              </Link>
            ))}
          </div>
        </nav>
      </div>

      <section className="home-quotes shell" aria-label="当前报价">
        {products.length ? (
          <CurrentQuotes products={products} now={now} />
        ) : (
          <div className="empty-state">
            <p>暂无公开报价</p>
            <Link href="/products" className="button-secondary mt-5">查看报价目录</Link>
          </div>
        )}
      </section>

      <Suspense fallback={null}>
        <SponsorShowcase />
      </Suspense>

      <nav className="home-resources shell" aria-label="更多工具与指南">
        {[
          { href: "/compare", title: "AI 模型与订阅对比" },
          { href: "/tools", title: "AI 工具" },
          { href: "/tools?category=skills", title: "Skills 技能库" },
          { href: "/skills", title: "AI 资讯与教程" },
          { href: "/guides/buying-checklist", title: "购买前检查" },
          { href: "/methodology", title: "数据方法" },
        ].map(({ href, title }) => (
          <Link href={href} key={href}><span>{title}</span><CaretRight size={16} aria-hidden="true" /></Link>
        ))}
      </nav>
    </main>
  );
}

function StandaloneBrandHome() {
  return <><ProductCatalogPage rawParams={{}} /><SponsorShowcase /></>;
}
