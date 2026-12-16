import Link from "next/link";
import { CaretDown, Check, Clock, Package, ShieldCheck, Stack } from "@phosphor-icons/react/ssr";
import { AdSlot } from "@/components/ad-slot";
import { OfferGroupTable } from "@/components/offer-table";
import { OfferScopeControls, type OfferFilterValues } from "@/components/offer-scope-controls";
import { JsonLd } from "@/components/structured-data";
import { ProductEvidence } from "@/components/product-evidence";
import { ProductHistoryPanel } from "@/components/product-history-panel";
import { ReportForm } from "@/components/report-form";
import { WatchButton } from "@/components/watch-button";
import { DELIVERY_TYPE_LABELS, isAuxiliaryCategory } from "@/lib/catalog";
import { exactTime, relativeTime } from "@/lib/format";
import { getProductGuide } from "@/lib/guides/registry";
import { getProductEvidenceSources, getProductSeoContent } from "@/lib/product-seo";
import { normalizeSearchQuery } from "@/lib/search";
import type { ContextualAds, ProductDetail } from "@/lib/types";
import { IS_PRIMARY_SITE } from "@/lib/brands";
import { SITE_URL } from "@/lib/site";
import { BrandProductOverview } from "@/components/brand-catalog";

export type RawSearchParams = Record<string, string | string[] | undefined>;

export function single(params: RawSearchParams, key: string) {
  const value = params[key];
  return Array.isArray(value) ? value[value.length - 1] || "" : value || "";
}

const FILTER_KEYS = ["q", "delivery_type", "period", "warranty", "auto_delivery", "updated_within_hours", "min_price", "max_price", "exclude", "sort", "source_platform"] as const;

/**
 * Build the API query for an offer scope.
 *
 * `comparable=false` in the page URL means "包含相关商品" (include everything),
 * so the API filter is simply omitted; `comparable=true` restricts the scope
 * to directly comparable offers. Sending `false` to the API would instead
 * return *only* non-comparable offers, which is never what the UI offers.
 */
export function offerQuery(params: RawSearchParams) {
  const query = new URLSearchParams();
  if (single(params, "comparable") !== "false") query.set("comparable", "true");
  if (single(params, "in_stock") === "true") query.set("in_stock", "true");
  for (const key of FILTER_KEYS) {
    const value = key === "q" ? normalizeSearchQuery(single(params, key)) : single(params, key);
    if (value) query.set(key, value);
  }
  return query;
}

export function filterValues(params: RawSearchParams): OfferFilterValues {
  return {
    comparable: single(params, "comparable") === "false" ? "false" : "true",
    in_stock: single(params, "in_stock"),
    warranty: single(params, "warranty"),
    delivery_type: single(params, "delivery_type"),
    period: single(params, "period"),
    auto_delivery: single(params, "auto_delivery"),
    updated_within_hours: single(params, "updated_within_hours"),
    min_price: single(params, "min_price"),
    max_price: single(params, "max_price"),
    exclude: single(params, "exclude"),
    sort: single(params, "sort"),
  };
}

export function ProductWorkspace({
  product,
  rawParams,
  query,
  filterAction,
  resetHref,
  hiddenFields = {},
  scopeExpanded = false,
  contextAds,
  toolbarHeader,
}: {
  product: ProductDetail;
  rawParams: RawSearchParams;
  query: URLSearchParams;
  filterAction: string;
  resetHref: string;
  hiddenFields?: Record<string, string>;
  /** True when the page widened the scope to all offers because no directly comparable offer existed. */
  scopeExpanded?: boolean;
  contextAds?: ContextualAds;
  toolbarHeader?: React.ReactNode;
}) {
  const canonical = `${SITE_URL}/products/${encodeURIComponent(product.slug)}`;
  const seo = getProductSeoContent(product.slug, product.display_name, product.description);
  const productGuide = getProductGuide(product.slug);
  const evidenceSources = getProductEvidenceSources(product.brand, product.official_reference, productGuide?.officialSources);
  const structuredData: Record<string, unknown> = {
    "@context": "https://schema.org",
    "@type": "Product",
    "@id": `${canonical}#product`,
    name: product.display_name,
    description: seo.intro,
    url: canonical,
    mainEntityOfPage: canonical,
    inLanguage: "zh-CN",
    isPartOf: { "@id": `${SITE_URL}/#website` },
    image: `${canonical}/opengraph-image`,
    category: product.product_type,
    brand: { "@type": "Brand", name: product.brand },
    citation: evidenceSources.map((source) => ({
      "@type": "WebPage",
      "@id": source.url,
      name: source.title,
      url: source.url,
      publisher: { "@type": "Organization", name: source.publisher },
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
  const filters = filterValues(rawParams);
  if (scopeExpanded) filters.comparable = "false";
  const guideFaq = productGuide?.faq[0];
  const comparableHref = (() => {
    const next = new URLSearchParams(query);
    next.set("comparable", "true");
    return `${filterAction}?${next.toString()}`;
  })();

  const quoteStats = <section className="product-quote-stats mt-6 flex flex-wrap items-center gap-x-6 gap-y-2 border-b border-[color:var(--line)] pb-4 text-sm text-[color:var(--muted)]" aria-label={`${product.display_name} 报价概况`}>
      <p className="flex items-center gap-1.5"><ShieldCheck size={16} />{product.trusted_offer_count} 条纳入统计</p>
      <p className="flex items-center gap-1.5"><Package size={16} />{product.in_stock_count} 条有货</p>
      <p className="flex items-center gap-1.5"><Stack size={16} />{product.offer_count} 条当前报价</p>
      <p className="flex items-center gap-1.5"><Clock size={16} />最近更新 {relativeTime(product.last_updated_at)}</p>
    </section>;

  return (
    <>
      <JsonLd data={structuredData} />
      <BrandProductOverview product={product} />
      {IS_PRIMARY_SITE && <>
        <div className="product-desktop-overview">{quoteStats}</div>
        <details className="product-mobile-overview">
          <summary><span>{product.display_name} · {product.offer_group_count.toLocaleString("zh-CN")} 组报价</span><span>报价概况<CaretDown size={13} aria-hidden="true" /></span></summary>
          {quoteStats}
        </details>
      </>}

      <OfferScopeControls
        action={filterAction}
        values={filters}
        resetHref={resetHref}
        hiddenFields={hiddenFields}
        toolbarHeader={toolbarHeader}
        showDeliveryShortcuts={!isAuxiliaryCategory(product.brand)}
        explicitComparable={single(rawParams, "comparable") === "true"}
        scopeExpanded={scopeExpanded}
      />

      {!IS_PRIMARY_SITE && <AdSlot placement="product_offers" limit={1} variant="compact" className="mb-6" />}

      <section className="product-offers-section pb-12" id="product-offers">
        {IS_PRIMARY_SITE ? <div className="catalog-results-heading">
          <h2>{filters.comparable === "false" ? "全部报价" : "可比报价"}<span>{product.offer_group_count.toLocaleString("zh-CN")} 组</span></h2>
          <WatchButton
            slug={product.slug}
            name={product.display_name}
            currency={product.price_currency}
            suggestedPrice={product.lowest_price}
            compact
          />
        </div> : <div className="product-offers-heading mb-5 border-b border-[color:var(--line-strong)] pb-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-3xl font-semibold tracking-[-.04em]">报价</h2>
            <WatchButton
              slug={product.slug}
              name={product.display_name}
              currency={product.price_currency}
              suggestedPrice={product.lowest_price}
              compact
            />
          </div>
          <p className="mt-2 text-sm text-[color:var(--muted)]">共 {product.offer_group_count} 组报价。直接查看店铺价格与库存，点击“去原站下单”前往店铺；同款其他店铺可点开比较。</p>
        </div>}
        {scopeExpanded ? (
          <p role="status" className="mb-5 rounded-[9px] border border-[color:var(--warning)]/40 bg-[color:var(--warning-soft)] px-4 py-3 text-sm leading-6 text-[color:var(--warning)]" data-vds-role="explanation">
            {hiddenFields.q
              ? "可比报价中无匹配，已自动包含相关商品（含体验号、号池、中转等）。"
              : "该商品当前没有可直接比较的报价（官方直充、成品账号等），已自动显示全部相关报价，包括号池、中转、体验号等不参与主最低价的形态。"}
            <Link prefetch={false} rel="nofollow" href={comparableHref} className="ml-1 underline underline-offset-4">只看可直接比较</Link>
          </p>
        ) : null}
        <OfferGroupTable
          key={`${product.slug}:${product.snapshot_id || "current"}:${query.toString()}`}
          groups={product.offer_groups}
          productSlug={product.slug}
          totalCount={product.offer_group_count}
          snapshotId={product.snapshot_id}
          filterQuery={query.toString()}
          contextAds={contextAds}
        />
      </section>

      {IS_PRIMARY_SITE && productGuide && (
        <section className="surface-subtle mb-12 p-5 md:p-7" aria-labelledby="buying-and-usage-guide">
          <div className="grid gap-7 lg:grid-cols-[1.05fr_.95fr]">
            <div>
              <p className="section-kicker">产品教程</p>
              <h2 id="buying-and-usage-guide" className="mt-3 text-2xl font-semibold tracking-[-.035em]">购买与使用</h2>
              <h3 className="mt-5 text-lg font-semibold">{productGuide.title}</h3>
              <p className="mt-2 max-w-3xl text-sm leading-6 text-[color:var(--muted)]">{productGuide.description}</p>
              <div className="mt-5 flex flex-wrap gap-2" aria-label="教程支持的交付类型">
                {productGuide.supportedDeliveryTypes.map((deliveryType) => (
                  <span key={deliveryType} className="rounded-full border border-[color:var(--line-strong)] bg-[color:var(--panel)] px-2.5 py-1 text-xs">
                    {DELIVERY_TYPE_LABELS[deliveryType] || deliveryType}
                  </span>
                ))}
              </div>
            </div>
          <div className="grid gap-5">
              <div>
                <h3 className="text-sm font-semibold">购买前提示</h3>
                <ul className="mt-3 grid gap-2 text-sm leading-6 text-[color:var(--muted)]">
                  {productGuide.buyingChecklist.slice(0, 3).map((item) => <li key={item} className="flex items-start gap-2"><span className="mt-1 grid size-5 shrink-0 place-items-center rounded-full bg-[color:var(--accent)] text-[color:var(--accent-ink)]"><Check size={12} weight="bold" /></span><span>{item}</span></li>)}
                </ul>
              </div>
              {guideFaq && (
                <div>
                  <h3 className="text-sm font-semibold">常见问题</h3>
                  <p className="mt-2 text-sm font-medium">{guideFaq.question}</p>
                  <p className="mt-1 text-sm leading-6 text-[color:var(--muted)]">{guideFaq.answer}</p>
                </div>
              )}
            </div>
          </div>
          <div className="mt-6 flex flex-wrap gap-3 border-t border-[color:var(--line-strong)] pt-5">
            <Link href={`/guides/products/${productGuide.productSlug}`} className="button-primary tactile">查看完整使用教程</Link>
            <Link href="/guides" className="button-secondary tactile">查看全部教程</Link>
          </div>
        </section>
      )}

      <section className="product-buying-notes border-t border-[color:var(--line-strong)] py-12" aria-labelledby="product-comparison-guide">
        <div className="max-w-5xl">
          <h2 id="product-comparison-guide" className="text-3xl font-semibold tracking-[-.04em]">购买前检查</h2>
          <ul className="decision-list mt-6 grid text-sm leading-6 text-[color:var(--muted)] md:grid-cols-2">
            {seo.comparisonPoints.map((point) => (
              <li key={point}>{point}</li>
            ))}
          </ul>
          <div className="mt-10 border-t hairline">
            <h3 className="py-5 text-xl font-semibold">常见问题</h3>
            {seo.faqs.map((faq) => (
              <details key={faq.question} className="group border-t hairline py-4 first:border-t-0">
                <summary className="cursor-pointer font-medium">{faq.question}</summary>
                <p className="mt-3 max-w-4xl text-sm leading-6 text-[color:var(--muted)]">{faq.answer}</p>
              </details>
            ))}
          </div>
        </div>
      </section>

      <section className="grid gap-10 border-t border-[color:var(--line-strong)] py-12 lg:grid-cols-[1.35fr_.65fr]">
        <div id="price-history"><h2 className="mb-2 text-3xl font-semibold tracking-[-.04em]">最近价格和库存变化</h2><p className="mb-5 text-sm text-[color:var(--muted)]">按天显示近期有货观测价、常见观测价和有货数量。</p><ProductHistoryPanel key={`${product.slug}:${single(rawParams, "source_platform")}`} slug={product.slug} sourcePlatform={single(rawParams, "source_platform")} /></div>
        <aside><ReportForm productSlug={product.slug} /></aside>
      </section>
      {IS_PRIMARY_SITE && <section aria-label="报价依据与下单说明">
        <ProductEvidence sources={evidenceSources} />
      </section>}
      <p className="border-t hairline py-5 text-xs text-[color:var(--muted)]">数据更新于：{exactTime(product.snapshot_at)}</p>
    </>
  );
}
