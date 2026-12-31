import type { MetadataRoute } from "next";
import { apiFetch, getMeta, getRelayStations, getSkills } from "@/lib/api";
import type { CommunitySkillPage } from "@/lib/types";
import { standaloneProduct } from "@/lib/product-identity";
import { SITE_URL } from "@/lib/site";
import { IS_PRIMARY_SITE } from "@/lib/brands";
import { getArticles } from "@/lib/site-content";
import { BRAND_TABS, PRODUCTS_PATH, brandCatalogPath } from "@/lib/catalog";
import { COST_CALCULATOR_PATH } from "@/lib/cost-calculator";
import {
  ARTICLES_PATH,
  COMPARE_PATH,
  GUIDES_PATH,
  JSON_TO_COCKPIT_PATH,
  NEWS_PATH,
  RELAYS_PATH,
  SHOP_SUBMIT_PATH,
  SKILLS_CATEGORY_HREF,
  TOOLS_PATH,
  TOTP_TOOL_PATH,
} from "@/lib/mobile-tabbar";
import { AI_TOOLS, toolPath } from "@/lib/ai-tools";
import { brandGuides, deliveryGuides, generalGuides, productGuides, workflowGuides } from "@/lib/guides/registry";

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
    comparable_offer_count?: number;
    sources: Record<string, { offer_count: number; last_updated_at: string }>;
  }>;
};

type MinimalSkillEntry = Pick<CommunitySkillPage["items"][number], "slug" | "kind" | "updated_at">;

async function getAllSkills(): Promise<MinimalSkillEntry[]> {
  let pageNumber = 1;
  const items: MinimalSkillEntry[] = [];
  while (true) {
    const page = await getSkills(`page=${pageNumber}&page_size=${API_PAGE_SIZE}`);
    if (!page) throw new Error("Google sitemap skills endpoint returned not found");
    if (page.total > MAX_SITEMAP_URLS) {
      throw new Error("Google skill sitemap exceeds supported size");
    }
    for (const item of page.items) {
      items.push({ slug: item.slug, kind: item.kind, updated_at: item.updated_at });
      if (items.length > MAX_SITEMAP_URLS) {
        throw new Error("Google skill sitemap exceeds supported size");
      }
    }
    if (items.length >= page.total) return items;
    if (page.items.length === 0) throw new Error("Google sitemap skills pagination stopped before total");
    pageNumber += 1;
  }
}

async function getAllPublishedArticles(): Promise<MetadataRoute.Sitemap> {
  const articleItems: MetadataRoute.Sitemap = [];
  let articlePage = 1;
  while (true) {
    const result = await getArticles(articlePage, API_PAGE_SIZE);
    if (result.total > MAX_SITEMAP_URLS) {
      throw new Error("Google article sitemap exceeds supported size");
    }
    for (const article of result.items) {
      articleItems.push({
        url: `${SITE_URL}${ARTICLES_PATH}/${encodeURIComponent(article.slug)}`,
        lastModified: validDate(article.updated_at),
      });
      if (articleItems.length >= MAX_SITEMAP_URLS) {
        throw new Error("Google article sitemap exceeds supported size");
      }
    }
    if (articlePage * result.page_size >= result.total) break;
    if (!result.items.length) {
      throw new Error("Google article sitemap pagination stopped before total");
    }
    articlePage += 1;
  }
  if (!articleItems.length) return [];
  const latestArticleMod = latestDate(articleItems.map((entry) => entry.lastModified));
  return [{ url: `${SITE_URL}${ARTICLES_PATH}`, lastModified: latestArticleMod }, ...articleItems];
}

function validDate(value: string | Date | null | undefined): Date | undefined {
  if (!value) return undefined;
  const date = value instanceof Date ? value : new Date(value);
  return Number.isNaN(date.getTime()) ? undefined : date;
}

function latestDate(values: Array<string | Date | null | undefined>): Date | undefined {
  let latest: Date | undefined;
  for (const value of values) {
    const date = validDate(value);
    if (date && (!latest || date.getTime() > latest.getTime())) {
      latest = date;
    }
  }
  return latest;
}

function escapeXml(value: string): string {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&apos;");
}

function dedupeEntries(entries: MetadataRoute.Sitemap): MetadataRoute.Sitemap {
  const seen = new Set<string>();
  const unique: MetadataRoute.Sitemap = [];
  for (const entry of entries) {
    if (seen.has(entry.url)) continue;
    seen.add(entry.url);
    unique.push(entry);
  }
  return unique;
}

function buildGuideEntries(): MetadataRoute.Sitemap {
  const detailEntries: MetadataRoute.Sitemap = [
    ...Object.entries(brandGuides).map(([brand, guide]) => ({
      url: `${SITE_URL}${GUIDES_PATH}/brands/${encodeURIComponent(brand)}`,
      lastModified: validDate(guide.lastReviewedAt),
    })),
    ...Object.entries(productGuides).map(([productSlug, guide]) => ({
      url: `${SITE_URL}${GUIDES_PATH}/products/${encodeURIComponent(productSlug)}`,
      lastModified: validDate(guide.lastReviewedAt),
    })),
    ...Object.entries(deliveryGuides).map(([deliveryType, guide]) => ({
      url: `${SITE_URL}${GUIDES_PATH}/delivery/${encodeURIComponent(deliveryType)}`,
      lastModified: validDate(guide.lastReviewedAt),
    })),
    ...Object.entries(generalGuides).map(([slug, guide]) => ({
      url: `${SITE_URL}${GUIDES_PATH}/${encodeURIComponent(slug)}`,
      lastModified: validDate(guide.lastReviewedAt),
    })),
    ...Object.entries(workflowGuides).map(([slug, guide]) => ({
      url: `${SITE_URL}${GUIDES_PATH}/workflows/${encodeURIComponent(slug)}`,
      lastModified: validDate(guide.lastReviewedAt),
    })),
  ];
  const latestGuideMod = latestDate(detailEntries.map((entry) => entry.lastModified));
  return [{ url: `${SITE_URL}${GUIDES_PATH}`, lastModified: latestGuideMod }, ...detailEntries];
}

/**
 * Curated high-signal sitemap dedicated to Google Search Console (/sitemap-google.xml).
 * Keeps the legacy /sitemap.xml untouched for Bing, Baidu, and IndexNow while
 * excluding high-churn thin shop pages, source×product slices, and utility pages.
 */
export async function buildGoogleSitemapEntries(): Promise<MetadataRoute.Sitemap> {
  const [articlePages, catalog, meta, skills] = await Promise.all([
    getAllPublishedArticles(),
    apiFetch<SitemapCatalog>("/api/v1/catalog/sitemap", 1, undefined, 16000),
    getMeta(),
    IS_PRIMARY_SITE ? getAllSkills() : Promise.resolve([] as MinimalSkillEntry[]),
  ]);

  const snapshotAt = validDate(catalog?.snapshot_at);

  const corePages: MetadataRoute.Sitemap = [
    { url: SITE_URL, lastModified: snapshotAt },
    ...(IS_PRIMARY_SITE ? [{ url: `${SITE_URL}${PRODUCTS_PATH}`, lastModified: snapshotAt }] : []),
    { url: `${SITE_URL}${COMPARE_PATH}`, lastModified: snapshotAt },
  ];

  const relayCount = IS_PRIMARY_SITE ? meta.relay_station_count : (await getRelayStations()).total;
  if (meta?.relay_hub_enabled !== false && (relayCount ?? 0) > 0) {
    corePages.push({ url: `${SITE_URL}${RELAYS_PATH}` });
  }

  const brandPages: MetadataRoute.Sitemap = BRAND_TABS.flatMap((brand) => {
    const matched = catalog.items.filter((product) => (standaloneProduct(product.slug)?.brand ?? product.brand) === brand);
    if (!matched.length) return [];
    return [{
      url: `${SITE_URL}${brandCatalogPath(brand)}`,
      lastModified: latestDate(matched.map((item) => item.last_updated_at)) || snapshotAt,
    }];
  });

  // Match /products/[slug] metadata indexability: only emit products with comparable offers.
  const productPages: MetadataRoute.Sitemap = catalog.items
    .filter((product) => product.comparable_offer_count === undefined || product.comparable_offer_count > 0)
    .map((product) => ({
      url: `${SITE_URL}${PRODUCTS_PATH}/${encodeURIComponent(product.slug)}`,
      lastModified: validDate(product.last_updated_at),
    }));

  const latestSkillToolMod = latestDate(
    skills.filter((item) => item.kind === "skill").map((item) => item.updated_at),
  );
  const toolPages: MetadataRoute.Sitemap = [
    { url: `${SITE_URL}${TOOLS_PATH}` },
    { url: `${SITE_URL}${TOTP_TOOL_PATH}` },
    { url: `${SITE_URL}${JSON_TO_COCKPIT_PATH}` },
    { url: `${SITE_URL}${COST_CALCULATOR_PATH}` },
    ...(IS_PRIMARY_SITE
      ? [
          { url: `${SITE_URL}${SKILLS_CATEGORY_HREF}`, lastModified: latestSkillToolMod },
          ...AI_TOOLS.map((tool) => ({ url: `${SITE_URL}${toolPath(tool.id)}` })),
        ]
      : []),
  ];

  const latestNewsArticleMod = latestDate(
    skills.filter((item) => item.kind === "article").map((item) => item.updated_at),
  );
  const skillEntries: MetadataRoute.Sitemap = IS_PRIMARY_SITE
    ? [
        { url: `${SITE_URL}${NEWS_PATH}`, lastModified: latestNewsArticleMod },
        ...skills.map((skill) => ({
          url: `${SITE_URL}${NEWS_PATH}/${encodeURIComponent(skill.slug)}`,
          lastModified: validDate(skill.updated_at),
        })),
      ]
    : [];

  const guidePages: MetadataRoute.Sitemap = IS_PRIMARY_SITE ? buildGuideEntries() : [];

  const submissionPages: MetadataRoute.Sitemap = [
    { url: `${SITE_URL}${SHOP_SUBMIT_PATH}` },
  ];

  const entries = dedupeEntries([
    ...corePages,
    ...brandPages,
    ...productPages,
    ...toolPages,
    ...skillEntries,
    ...articlePages,
    ...guidePages,
    ...submissionPages,
  ]);

  if (entries.length > MAX_SITEMAP_URLS) {
    throw new Error(`Google sitemap has ${entries.length} URLs and must be split before it can be served`);
  }
  return entries;
}

export function renderSitemapXml(entries: MetadataRoute.Sitemap): string {
  const lines = [
    '<?xml version="1.0" encoding="UTF-8"?>',
    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
  ];
  for (const entry of entries) {
    lines.push("<url>");
    lines.push(`<loc>${escapeXml(entry.url)}</loc>`);
    const lastmod = validDate(entry.lastModified);
    if (lastmod) {
      lines.push(`<lastmod>${lastmod.toISOString()}</lastmod>`);
    }
    lines.push("</url>");
  }
  lines.push("</urlset>");
  return `${lines.join("\n")}\n`;
}
