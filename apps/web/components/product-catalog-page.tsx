import Link from "next/link";
import { CatalogScrollNav } from "@/components/catalog-scroll-nav";
import { CatalogRetryButton, CatalogTimeoutRecovery } from "@/components/catalog-timeout-recovery";
import { BrandCatalogFrame } from "@/components/brand-catalog";
import { IS_PRIMARY_SITE } from "@/lib/brands";
import { notFound } from "next/navigation";
import { ArrowRight, ArrowUpRight } from "@phosphor-icons/react/ssr";
import { AdSlot } from "@/components/ad-slot";
import { SponsorCard } from "@/components/sponsor-card";
import { SponsorGroup } from "@/components/sponsor-group";
import { OfferGroupTable } from "@/components/offer-table";
import { OfferScopeControls } from "@/components/offer-scope-controls";
import { PlatformIcon } from "@/components/platform-icon";
import { filterValues, offerQuery, ProductWorkspace, single, type RawSearchParams } from "@/components/product-workspace";
import { ReportForm } from "@/components/report-form";
import { RelayCatalogPage } from "@/components/relay-catalog-page";
import { getCatalogGroups, getMeta, getProduct, getProductForPage, getRelayStations } from "@/lib/api";
import { getContextualAds, getKmdianSponsor } from "@/lib/contextual-ads";
import { exactTime, relativeTime } from "@/lib/format";
import { normalizeSearchQuery } from "@/lib/search";
import { getBrandSeoContent } from "@/lib/brand-seo";
import { getProductSeoContent } from "@/lib/product-seo";
import { breadcrumbJsonLd, JsonLd } from "@/components/structured-data";
import type { ContextualAds, Meta } from "@/lib/types";
import { BRAND_TABS, type BrandName, type ProductCategory, PRODUCT_CATEGORIES, brandCatalogPath, PRODUCT_TABS, OFFICIAL_PLAN_SOURCES, RELAY_CATALOG_HREF, STANDALONE_PRODUCTS, isAuxiliaryCategory, storefrontPlans } from "@/lib/catalog";
import { JevRelayProduct } from "@/components/jev-relay-product";

const EMPTY_META: Meta = { platforms: [], brands: [], source_platforms: [], product_types: [], tags: [] };

function withQuery(path: string, query: URLSearchParams) {
  const value = query.toString();
  return value ? `${path}${path.includes("?") ? "&" : "?"}${value}` : path;
}

const NARROWING_KEYS = ["source_platform", "delivery_type", "period", "warranty", "auto_delivery", "updated_within_hours", "min_price", "max_price", "exclude", "in_stock"] as const;

/** True when the URL narrows the offer scope beyond the default comparable filter. */
export function hasNarrowingFilters(rawParams: RawSearchParams) {
  return Boolean(normalizeSearchQuery(single(rawParams, "q"))) || NARROWING_KEYS.some((key) => Boolean(single(rawParams, key)));
}

export async function ProductCatalogPage({ rawParams, productSlug = "", catalogBrand = "" }: { rawParams: RawSearchParams; productSlug?: string; catalogBrand?: BrandName | "" }) {
  if (catalogBrand) rawParams = { ...rawParams, brand: catalogBrand, platform: catalogBrand };
  const basePath = catalogBrand ? brandCatalogPath(catalogBrand) : "/products";
  if (!productSlug && (single(rawParams, "brand") || single(rawParams, "platform")) === "中转站") {
    return <RelayCatalogPage rawParams={rawParams} basePath="/products" />;
  }
  if (!productSlug) {
    const service = STANDALONE_PRODUCTS.find((item) => item.label === (single(rawParams, "brand") || single(rawParams, "platform")));
    if (service) productSlug = service.slug;
  }
  let detailQuery = offerQuery(rawParams);
  const searchQuery = normalizeSearchQuery(single(rawParams, "q"));
  const [initialProduct, metaResult] = await Promise.all([
    productSlug ? getProductForPage(productSlug, detailQuery.toString()) : Promise.resolve(null),
    getMeta().catch(() => null),
  ]);
  const meta = metaResult || EMPTY_META;
  if (initialProduct === "busy") {
    return (
      <main id="main-content" className="catalog-page shell">
        <section className="catalog-empty" role="alert">
          <h1>报价暂时无法加载</h1>
          <CatalogRetryButton />
          <Link href="/products" prefetch={false}>返回报价目录</Link>
        </section>
      </main>
    );
  }
  if (productSlug && !initialProduct) notFound();
  let product = initialProduct;
  // Widen a product's default scope only when it has related offers and the
  // visitor has not explicitly narrowed the scope. Keep the explanation in
  // ProductWorkspace so related offers cannot be mistaken for comparable ones.
  let scopeExpanded = false;
  if (
    product &&
    product.offer_group_count === 0 &&
    single(rawParams, "comparable") === "" &&
    (Boolean(searchQuery) || !hasNarrowingFilters(rawParams))
  ) {
    const widened = new URLSearchParams(detailQuery);
    widened.delete("comparable");
    const fallback = await getProduct(product.slug, widened.toString()).catch(() => null);
    if (fallback && fallback.offer_group_count > 0) {
      product = fallback;
      detailQuery = widened;
      scopeExpanded = true;
    }
  }

  const activeBrand = product?.brand || single(rawParams, "brand") || single(rawParams, "platform");
  const isJevCatalog = IS_PRIMARY_SITE && catalogBrand === "JEV" && !product;
  const activeSourcePlatform = single(rawParams, "source_platform");
  const kmdian = IS_PRIMARY_SITE && !isJevCatalog
    ? meta.source_platforms.find((source) => source.id === "kmdian")
    : undefined;
  const sources = kmdian ? [kmdian, ...meta.source_platforms.filter((source) => source.id !== "kmdian")] : meta.source_platforms;
  const kmdianSelected = IS_PRIMARY_SITE && !isJevCatalog && activeSourcePlatform === "kmdian";
  let catalogQuery = new URLSearchParams(detailQuery);
  catalogQuery.delete("platform");
  if (activeBrand) catalogQuery.set("brand", activeBrand);
  if (searchQuery) catalogQuery.set("q", searchQuery);
  let catalogLoadFailed = false;
  let catalogTimedOut = false;
  const [brandAds, initialCatalog, jevRelays, kmdianSponsor] = await Promise.all([
    isJevCatalog || kmdianSelected ? Promise.resolve<ContextualAds>({}) : getContextualAds(activeBrand, IS_PRIMARY_SITE ? (product ? "product_offers" : "catalog_top") : undefined),
    product || isJevCatalog ? Promise.resolve(null) : getCatalogGroups(catalogQuery.toString()).catch((error: unknown) => {
      catalogLoadFailed = true;
      catalogTimedOut = error instanceof Error && error.name === "TimeoutError";
      return null;
    }),
    isJevCatalog ? getRelayStations().catch(() => null) : Promise.resolve(null),
    kmdianSelected ? getKmdianSponsor() : undefined,
  ]);
  // This campaign sits directly below the source rail on all screen sizes.
  // Omit toolbar so the mobile quote table does not insert a second banner.
  const contextAds: ContextualAds = kmdianSponsor ? { detail: [kmdianSponsor] } : brandAds;
  let catalog = initialCatalog;
  let catalogScopeExpanded = false;
  if (
    !product &&
    !isJevCatalog &&
    catalog &&
    catalog.total === 0 &&
    Boolean(searchQuery) &&
    single(rawParams, "comparable") === ""
  ) {
    const widened = new URLSearchParams(catalogQuery);
    widened.delete("comparable");
    const fallback = await getCatalogGroups(widened.toString()).catch(() => null);
    if (fallback && fallback.total > 0) {
      catalog = fallback;
      catalogQuery = widened;
      catalogScopeExpanded = true;
    }
  }
  const productTabBrand = PRODUCT_CATEGORIES.includes(activeBrand as ProductCategory)
    ? activeBrand as ProductCategory
    : null;
  const productTabs = productTabBrand
    ? (IS_PRIMARY_SITE ? storefrontPlans(productTabBrand) : PRODUCT_TABS[productTabBrand])
    : [];
  const officialTabs = productTabs.filter((tab) => !tab.other);
  const otherTabs = productTabs.filter((tab) => tab.other);
  const officialSource = productTabBrand ? OFFICIAL_PLAN_SOURCES[productTabBrand] : undefined;
  const filters = filterValues(rawParams);
  if (scopeExpanded || catalogScopeExpanded) filters.comparable = "false";
  // Page URLs retain comparable=false; the API intentionally omits it when
  // including related offers. Reusing the API query here would lose that choice.
  const scopeQuery = new URLSearchParams(Object.entries(filters).filter(([, value]) => value));
  // Default scope must link to indexable canonical pages, not noindex variants.
  if (scopeQuery.get("comparable") === "true") scopeQuery.delete("comparable");
  if (activeSourcePlatform) scopeQuery.set("source_platform", activeSourcePlatform);
  if (searchQuery) scopeQuery.set("q", searchQuery);
  const hasActiveFilters = Boolean(searchQuery || activeSourcePlatform || hasNarrowingFilters(rawParams) || filters.comparable === "false");
  const scopedRel = scopeQuery.size > 0 ? "nofollow" : undefined;
  const catalogHref = (brand = "") => {
    return withQuery(brandCatalogPath(brand), scopeQuery);
  };
  const productHref = (slug: string) => withQuery(`/products/${encodeURIComponent(slug)}`, scopeQuery);
  const sourceHref = (sourcePlatform = "") => {
    const next = new URLSearchParams(scopeQuery);
    if (sourcePlatform) next.set("source_platform", sourcePlatform);
    else next.delete("source_platform");
    if (!product && activeBrand && !catalogBrand) next.set("brand", activeBrand);
    return withQuery(product ? `/products/${encodeURIComponent(product.slug)}` : basePath, next);
  };
  const navigationQuery = new URLSearchParams();
  if (!product && activeBrand && !catalogBrand) navigationQuery.set("brand", activeBrand);
  if (activeSourcePlatform) navigationQuery.set("source_platform", activeSourcePlatform);
  if (searchQuery) navigationQuery.set("q", searchQuery);
  const navigationHref = withQuery(product ? `/products/${encodeURIComponent(product.slug)}` : basePath, navigationQuery);
  const clearFiltersHref = brandCatalogPath(activeBrand);
  const relatedQuery = new URLSearchParams(scopeQuery);
  relatedQuery.set("comparable", "false");
  const relatedHref = withQuery(brandCatalogPath(activeBrand), relatedQuery);
  const comparableOnlyQuery = new URLSearchParams(scopeQuery);
  if (activeBrand && !catalogBrand) comparableOnlyQuery.set("brand", activeBrand);
  comparableOnlyQuery.set("comparable", "true");
  const comparableOnlyHref = withQuery(basePath, comparableOnlyQuery);
  const hiddenFields = {
    ...(!product && activeBrand && !catalogBrand ? { brand: activeBrand } : {}),
    ...(activeSourcePlatform ? { source_platform: activeSourcePlatform } : {}),
    ...(searchQuery ? { q: searchQuery } : {}),
  };
  const headingTitle = product ? `${product.display_name} 比价` : searchQuery ? `“${searchQuery}”的报价` : activeBrand ? `${activeBrand} 比价` : "AI 订阅比价";
  const intro = product ? getProductSeoContent(product.slug, product.display_name, product.description).intro
    : BRAND_TABS.includes(activeBrand as BrandName) ? getBrandSeoContent(activeBrand as BrandName).description : "比较公开商品的价格、库存、交付方式和更新时间。";
  const sourceNavigation = <div className="catalog-source-row">
    <CatalogScrollNav className="catalog-sources" label="来源平台筛选" activeKey={activeSourcePlatform || "all"}>
      <Link prefetch={false} rel={scopedRel} href={sourceHref()} aria-current={!activeSourcePlatform ? "page" : undefined}>全部来源</Link>
      {sources.map((source) => (
        <Link prefetch={false} rel="nofollow" key={source.id} href={sourceHref(source.id)} aria-current={activeSourcePlatform === source.id ? "page" : undefined}
          className={source === kmdian ? "catalog-kmdian" : undefined}>
          {source === kmdian && <img src="/sponsors/kmdian.svg" width={17} height={17} alt="" />}
          {source.label}
        </Link>
      ))}
    </CatalogScrollNav>
    {!metaResult ? <span className="catalog-source-error" role="status">来源选项暂不可用</span> : null}
  </div>;
  const sponsor = contextAds.toolbar;
  const toolbarHeader = IS_PRIMARY_SITE && (
    <div className="directory-source-line">
      {sourceNavigation}
      {kmdianSponsor ? (
        <aside className="directory-sponsor catalog-kmdian-sponsor" aria-label="卡密小店赞助" data-placement={kmdianSponsor.placement}>
          <SponsorCard item={kmdianSponsor} variant="intake" shortCta={kmdianSponsor.cta_text?.startsWith("立即注册") ? "立即注册" : "了解详情"} />
        </aside>
      ) : sponsor && <SponsorGroup items={sponsor} className={`directory-sponsor directory-sponsor-desktop${!activeBrand && !product ? " catalog-sponsors-all" : ""}`} />}
    </div>
  );

  return (
    <main id="main-content" className="catalog-page shell" aria-labelledby="catalog-page-title">
      {catalogBrand ? <JsonLd data={breadcrumbJsonLd([{ name: "首页", path: "/" }, { name: `${catalogBrand} 比价`, path: basePath }])} /> : null}

      <BrandCatalogFrame brand={activeBrand} product={product} title={headingTitle} intro={intro} navigation={
          <CatalogScrollNav className="catalog-brands" label="品牌与商品筛选" activeKey={activeBrand || product?.slug || "all"}>
            <Link prefetch={false} rel={scopedRel} href={catalogHref()} aria-current={!activeBrand ? "page" : undefined}><PlatformIcon platform="" size={19} />全部商品</Link>
            {PRODUCT_CATEGORIES.map((brand) => (
              <Link prefetch={false} rel={scopedRel || (isAuxiliaryCategory(brand) ? "nofollow" : undefined)} key={brand} href={catalogHref(brand)} aria-current={activeBrand === brand ? "page" : undefined}>
                <PlatformIcon platform={brand} size={19} />{brand}
              </Link>
            ))}
            {meta.relay_hub_enabled !== false ? (
              <Link prefetch={false} href={RELAY_CATALOG_HREF} className="catalog-relay-link"><PlatformIcon platform="中转站" size={19} />AI 服务<ArrowUpRight size={14} aria-hidden="true" /></Link>
            ) : null}
          </CatalogScrollNav>
        }>

        <div className="catalog-content">
          {isJevCatalog ? <JevRelayProduct data={jevRelays} /> : <>
          {productTabs.length > 0 ? (
            <div className="catalog-plans">
              <div className="catalog-plan-row">
                <span className="catalog-plan-label">{officialTabs.length ? "官方套餐" : "商品类别"}</span>
                <CatalogScrollNav className="catalog-plan-options" label="商品类型筛选" activeKey={product?.slug || activeBrand || "all"}>
                  <Link prefetch={false} rel={scopedRel} href={catalogHref(activeBrand)} aria-current={!product ? "page" : undefined} className="filter-chip">全部</Link>
                  {(officialTabs.length ? officialTabs : otherTabs).map((tab) => (
                    <Link prefetch={false} rel={scopedRel} key={tab.slug} href={productHref(tab.slug)} aria-current={product?.slug === tab.slug ? "page" : undefined} className="filter-chip">{tab.label}</Link>
                  ))}
                </CatalogScrollNav>
                {officialSource ? <a href={officialSource} target="_blank" rel="noreferrer" className="catalog-official-link">官网套餐 <ArrowUpRight size={14} aria-hidden="true" /></a> : null}
              </div>
              {officialTabs.length > 0 && otherTabs.length > 0 ? (
                <details className="catalog-other-plans" open={otherTabs.some((tab) => tab.slug === product?.slug)}>
                  <summary>其他商品</summary>
                  <CatalogScrollNav label="其他商品筛选" className="catalog-plan-options" activeKey={product?.slug || "all"}>
                    {otherTabs.map((tab) => (
                      <Link prefetch={false} rel={scopedRel} key={tab.slug} href={productHref(tab.slug)} aria-current={product?.slug === tab.slug ? "page" : undefined} className="filter-chip">{tab.label}</Link>
                    ))}
                  </CatalogScrollNav>
                </details>
              ) : null}
            </div>
          ) : null}

          {!IS_PRIMARY_SITE && sourceNavigation}

          {product ? (
            <ProductWorkspace product={product} rawParams={rawParams} query={detailQuery} filterAction={`/products/${encodeURIComponent(product.slug)}`} resetHref={navigationHref} hiddenFields={hiddenFields} scopeExpanded={scopeExpanded} contextAds={contextAds} toolbarHeader={toolbarHeader} />
          ) : (
            <>
              <OfferScopeControls
                action={basePath}
                values={filters}
                hiddenFields={hiddenFields}
                resetHref={navigationHref}
                compact
                showDeliveryShortcuts={!isAuxiliaryCategory(activeBrand)}
                toolbarHeader={toolbarHeader}
                explicitComparable={single(rawParams, "comparable") === "true"}
                scopeExpanded={catalogScopeExpanded}
              />
              {catalog ? (
                <>
                  {!IS_PRIMARY_SITE && <AdSlot placement="catalog_top" limit={2} variant="compact" className="catalog-ad" />}
                  <section className="catalog-results" aria-labelledby="catalog-results-title">
                    <div className="catalog-results-heading">
                      <h2 id="catalog-results-title">{filters.comparable === "false" ? "全部报价" : "可比报价"}<span>{catalog.total.toLocaleString("zh-CN")} 组</span></h2>
                      <time dateTime={catalog.last_updated_at || undefined} title={exactTime(catalog.last_updated_at)}>{catalog.last_updated_at ? `${relativeTime(catalog.last_updated_at)}更新` : "暂无更新"}</time>
                    </div>
                    {catalogScopeExpanded ? (
                      <p role="status" className="mb-4 rounded-[9px] border border-[color:var(--warning)]/40 bg-[color:var(--warning-soft)] px-4 py-2.5 text-sm leading-6 text-[color:var(--warning)]">
                        可比报价中无匹配，已自动包含相关商品。
                        <Link prefetch={false} rel="nofollow" href={comparableOnlyHref} className="ml-1.5 underline underline-offset-4">只看可比</Link>
                      </p>
                    ) : null}
                    {catalog.items.length > 0 ? (
                      <OfferGroupTable key={`${activeBrand || "all"}:${catalog.snapshot_id || "current"}:${catalogQuery.toString()}`} groups={catalog.items} totalCount={catalog.total} snapshotId={catalog.snapshot_id} filterQuery={catalogQuery.toString()} loadMorePath="/api/v1/catalog/groups" contextAds={contextAds} />
                    ) : (
                      <div className="catalog-empty">
                        <h3>{hasActiveFilters ? "没有匹配的报价" : "暂无可比报价"}</h3>
                        <p>{hasActiveFilters ? "试试减少筛选条件，或更换关键词。" : "可以稍后再来，或查看其他商品。"}</p>
                        <div className="flex flex-wrap justify-center gap-3">
                          {searchQuery && activeBrand ? <Link prefetch={false} rel={scopedRel} href={catalogHref()} className="button-primary">搜索全部品牌<ArrowRight size={16} aria-hidden="true" /></Link> : null}
                          <Link prefetch={false} rel="nofollow" href={hasActiveFilters ? clearFiltersHref : relatedHref} className="button-secondary">{hasActiveFilters ? "清除筛选" : "查看相关报价"}<ArrowRight size={16} aria-hidden="true" /></Link>
                        </div>
                      </div>
                    )}
                    {!catalog.items.length && productTabs.length > 0 ? (
                      <nav className="catalog-empty-products" aria-label={`${activeBrand} 商品`}>
                        {productTabs.map((tab) => <Link prefetch={false} key={tab.slug} href={productHref(tab.slug)}>{tab.label}<ArrowRight size={15} aria-hidden="true" /></Link>)}
                      </nav>
                    ) : null}
                  </section>
                  <div className="catalog-bottom">
                    <details className="catalog-report"><summary>反馈报价问题</summary><div className="catalog-report-form"><ReportForm /></div></details>
                    <time dateTime={catalog.snapshot_at || undefined}>{exactTime(catalog.snapshot_at)}</time>
                  </div>
                </>
              ) : catalogLoadFailed ? (
                <section className="catalog-empty" role="alert">
                  <h2>报价暂时无法加载</h2>
                  {catalogTimedOut ? <CatalogTimeoutRecovery key={catalogQuery.toString()} /> : <p>筛选条件已保留，请稍后重试。</p>}
                  <Link prefetch={false} href={catalogHref(activeBrand)} className="button-primary">重新读取报价</Link>
                </section>
              ) : null}
            </>
          )}
          <section className="mt-8 border-t border-[color:var(--line)] pt-6" aria-label="关于这些报价">
            {!IS_PRIMARY_SITE && <h2 className="text-xl font-semibold">关于这些报价</h2>}
            <p className="mt-2 max-w-4xl text-sm leading-6 text-[color:var(--muted)]">{intro}</p>
            <Link prefetch={false} href="/compare" className="mt-2 inline-block text-sm underline underline-offset-4">比较 ChatGPT、Claude 与 Gemini</Link>
          </section>
          </>}
        </div>
      </BrandCatalogFrame>
    </main>
  );
}
