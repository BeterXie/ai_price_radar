import type { MetadataRoute } from "next";
import { apiFetch, getMeta, getRelayStations, getSkills, getWeeklyReports } from "@/lib/api";
import type { CommunitySkillPage } from "@/lib/types";
import { standaloneProduct } from "@/lib/product-identity";
import { SITE_URL } from "@/lib/site";
import { isIndexableSourceProduct } from "@/lib/seo-text";
import { IS_PRIMARY_SITE } from "@/lib/brands";
import { getArticles } from "@/lib/site-content";
import { BRAND_TABS, brandCatalogPath } from "@/lib/catalog";
import { SKILLS_CATEGORY_HREF, TOOLS_PATH } from "@/lib/mobile-tabbar";
import { AI_TOOLS, toolPath } from "@/lib/ai-tools";

import { brandGuides, deliveryGuides, generalGuides, productGuides, workflowGuides } from "@/lib/guides/registry";

// The sitemap reflects API-backed catalog, source, shop, and skill data. Keep
// it runtime-generated so a production image can build without a live API.
export const dynamic = "force-dynamic";

const GUIDE_LAST_MODIFIED = new Date("2026-08-03");
const API_PAGE_SIZE = 100;
const MAX_SITEMAP_URLS = 50000;

type SitemapCatalog = {
  snapshot_id: number | null;
  snapshot_at: string | null;
  shop_tokens: string[];
  items: Array<{
    slug: string;
    brand: string;
    last_updated_at: string;
    sources: Record<string, { offer_count: number; last_updated_at: string }>;
  }>;
};

async function getAllSkills(): Promise<CommunitySkillPage> {
  let pageNumber = 1;
  let firstPage: CommunitySkillPage | null = null;
  const items: CommunitySkillPage["items"] = [];
  while (true) {
    const page = await getSkills(`page=${pageNumber}&page_size=${API_PAGE_SIZE}`);
    if (!page) throw new Error("Sitemap skills endpoint returned not found");
    firstPage ||= page;
    items.push(...page.items);
    if (items.length >= page.total) return { ...firstPage, items, total: items.length };
    if (page.items.length === 0) throw new Error("Sitemap skills pagination stopped before total");
    pageNumber += 1;
  }
}

function validDate(value: string | null | undefined) {
  if (!value) return undefined;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? undefined : date;
}

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const articlePages: MetadataRoute.Sitemap = [{ url: `${SITE_URL}/articles` }];
  let articlePage = 1;
  while (true) {
    const result = await getArticles(articlePage, 100);
    for (const article of result.items) articlePages.push({ url: `${SITE_URL}/articles/${article.slug}`, lastModified: validDate(article.updated_at) });
    if (articlePage * result.page_size >= result.total) break;
    if (!result.items.length || articlePages.length >= MAX_SITEMAP_URLS) throw new Error("Article sitemap exceeds supported size");
    articlePage += 1;
  }
  const staticPages: MetadataRoute.Sitemap = [
    { url: SITE_URL },
    ...(IS_PRIMARY_SITE ? [{ url: `${SITE_URL}/products` }] : []),
    { url: `${SITE_URL}/skills` },
    { url: `${SITE_URL}/shops` },

    { url: `${SITE_URL}/sources` },
    { url: `${SITE_URL}${TOOLS_PATH}` },
    { url: `${SITE_URL}/tools/2fa` },
    { url: `${SITE_URL}/tools/json-to-cockpit`, lastModified: GUIDE_LAST_MODIFIED },
    { url: `${SITE_URL}/tools/cost-calculator` },
    { url: `${SITE_URL}/reports` },
    { url: `${SITE_URL}/shops/submit` },
    { url: `${SITE_URL}/watchlist` },
    { url: `${SITE_URL}/methodology` },
    { url: `${SITE_URL}/corrections` },
    { url: `${SITE_URL}/developers` },
    { url: `${SITE_URL}/about` },
    { url: `${SITE_URL}/privacy` },
    { url: `${SITE_URL}/terms` },
    { url: `${SITE_URL}/security` },
  ];
  const guidePages: MetadataRoute.Sitemap = [
    { url: `${SITE_URL}/guides`, lastModified: GUIDE_LAST_MODIFIED },
    ...Object.keys(brandGuides).map((brand) => ({ url: `${SITE_URL}/guides/brands/${encodeURIComponent(brand)}`, lastModified: GUIDE_LAST_MODIFIED })),
    ...Object.keys(productGuides).map((productSlug) => ({ url: `${SITE_URL}/guides/products/${encodeURIComponent(productSlug)}`, lastModified: GUIDE_LAST_MODIFIED })),
    ...Object.keys(deliveryGuides).map((deliveryType) => ({ url: `${SITE_URL}/guides/delivery/${encodeURIComponent(deliveryType)}`, lastModified: GUIDE_LAST_MODIFIED })),
    ...Object.keys(generalGuides).map((slug) => ({ url: `${SITE_URL}/guides/${encodeURIComponent(slug)}`, lastModified: GUIDE_LAST_MODIFIED })),
    ...Object.keys(workflowGuides).map((slug) => ({ url: `${SITE_URL}/guides/workflows/${encodeURIComponent(slug)}`, lastModified: GUIDE_LAST_MODIFIED })),
  ];

  const [catalog, meta, skillsData, weeklyReports] = await Promise.all([
    // Leave room for the catalog queue's Retry-After and one bounded retry.
    apiFetch<SitemapCatalog>("/api/v1/catalog/sitemap", 1, undefined, 16000),
    getMeta(),
    IS_PRIMARY_SITE ? getAllSkills() : Promise.resolve({ items: [] } as unknown as CommunitySkillPage),
    getWeeklyReports().catch(() => []),
  ]);


  const snapshotAt = validDate(catalog?.snapshot_at);
  const brandPages: MetadataRoute.Sitemap = BRAND_TABS
    .filter((brand) => catalog.items.some((product) => (standaloneProduct(product.slug)?.brand ?? product.brand) === brand))
    .map((brand) => ({ url: `${SITE_URL}${brandCatalogPath(brand)}`, lastModified: snapshotAt }));
  staticPages.push({ url: `${SITE_URL}/compare`, lastModified: snapshotAt });
  if (IS_PRIMARY_SITE) {
    staticPages.push({ url: SITE_URL + SKILLS_CATEGORY_HREF }, ...AI_TOOLS.map(tool => ({ url: SITE_URL + toolPath(tool.id) })));
    for (const view of ["drops", "rises", "team"]) {
      staticPages.push({ url: `${SITE_URL}/alerts?view=${view}` });
    }
  }
  if (snapshotAt) {
    staticPages[0].lastModified = snapshotAt;
    staticPages[1].lastModified = snapshotAt;
  }

  if (meta?.advertise_enabled) {
    staticPages.push({ url: `${SITE_URL}/advertise`, lastModified: snapshotAt });
  }
  const relayCount = IS_PRIMARY_SITE ? meta.relay_station_count : (await getRelayStations()).total;
  if (meta?.relay_hub_enabled !== false && (relayCount ?? 0) > 0) {
    staticPages.push({ url: `${SITE_URL}/relays`, lastModified: snapshotAt });
  }

  // Counts and dates share the same pinned snapshot as the global product list.
  const sources = new Set(meta.source_platforms.map(({ id }) => id)
    .filter((id) => catalog.items.some(({ sources }) => Object.hasOwn(sources, id))));
  const sourcePlatformPages: MetadataRoute.Sitemap = Array.from(sources, (source) => ({
    url: `${SITE_URL}/sources/${encodeURIComponent(source)}`,
    lastModified: snapshotAt,
  }));

  // Shop pages – only shops with public offers.
  const shopPages: MetadataRoute.Sitemap = catalog.shop_tokens.map((token) => ({
    url: `${SITE_URL}/shops/${encodeURIComponent(token)}`,
    lastModified: snapshotAt,
  }));

  const productPages: MetadataRoute.Sitemap = catalog.items.map((product) => ({
    url: `${SITE_URL}/products/${encodeURIComponent(product.slug)}`,
    lastModified: validDate(product.last_updated_at) || snapshotAt,
  }));

  const sourceProductPages: MetadataRoute.Sitemap = catalog.items.flatMap((product) =>
    Object.entries(product.sources)
      .filter(([source, info]) => sources.has(source) && isIndexableSourceProduct(info.offer_count))
      .map(([source, info]) => ({
        url: `${SITE_URL}/sources/${encodeURIComponent(source)}/products/${encodeURIComponent(product.slug)}`,
        lastModified: validDate(info.last_updated_at) || snapshotAt,
      })),
  );

  // Community Skills & Degradation Benchmark Lab pages
  const skillPages: MetadataRoute.Sitemap = skillsData.items.map((skill) => ({
    url: `${SITE_URL}/skills/${encodeURIComponent(skill.slug)}`,
    lastModified: validDate(skill.updated_at) || snapshotAt,
  }));

  const reportPages: MetadataRoute.Sitemap = weeklyReports.map((report) => ({
    url: `${SITE_URL}/reports/${encodeURIComponent(report.week)}`,
    lastModified: validDate(report.ends_at) || snapshotAt,
  }));

  const entries: MetadataRoute.Sitemap = [
    ...staticPages.filter(entry => IS_PRIMARY_SITE || !entry.url.endsWith("/skills")),
    ...(IS_PRIMARY_SITE ? guidePages : []),
    ...articlePages,
    ...reportPages,
    ...brandPages,
    ...sourcePlatformPages,
    ...shopPages,
    ...productPages,
    ...sourceProductPages,
    ...skillPages,
  ];
  if (entries.length > MAX_SITEMAP_URLS) {
    throw new Error(`Sitemap has ${entries.length} URLs and must be split before it can be served`);
  }
  return entries;
}
