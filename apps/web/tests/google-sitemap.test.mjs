import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import { GET as getGoogleSitemap } from "../app/sitemap-google.xml/route.ts";
import { renderSitemapXml } from "../lib/google-sitemap.ts";
import robots from "../app/robots.ts";
import { AI_TOOLS, toolPath } from "../lib/ai-tools.ts";
import { brandGuides, deliveryGuides, generalGuides, productGuides, workflowGuides } from "../lib/guides/registry.ts";
import { SKILLS_CATEGORY_HREF } from "../lib/mobile-tabbar.ts";
import { SITE_URL } from "../lib/site.ts";
import { generateMetadata as shopDetailMetadata } from "../app/shops/[token]/page.tsx";
import { generateMetadata as shopsIndexMetadata } from "../app/shops/page.tsx";
import { metadata as sourcesIndexMetadata } from "../app/sources/page.tsx";
import { generateMetadata as sourceDetailMetadata } from "../app/sources/[source]/page.tsx";
import { generateMetadata as sourceProductMetadata } from "../app/sources/[source]/products/[slug]/page.tsx";
import { metadata as watchlistMetadata } from "../app/watchlist/page.tsx";
import { generateMetadata as alertsMetadata } from "../app/alerts/page.tsx";
import { generateMetadata as articlesMetadata } from "../app/articles/page.tsx";
import { generateMetadata as correctionsMetadata } from "../app/corrections/page.tsx";
import { generateMetadata as skillsIndexMetadata } from "../app/skills/page.tsx";
import { metadata as shopSubmitMetadata } from "../app/shops/submit/page.tsx";

const require = createRequire(import.meta.url);
require.extensions[".css"] = () => {};
const { generateMetadata: toolsMetadata } = require("../app/tools/page.tsx");

function extractEntries(xml) {
  return [...xml.matchAll(/<url>\n<loc>([^<]+)<\/loc>(?:\n<lastmod>([^<]+)<\/lastmod>)?\n<\/url>/g)].map((match) => ({
    url: match[1]
      .replaceAll("&amp;", "&")
      .replaceAll("&lt;", "<")
      .replaceAll("&gt;", ">")
      .replaceAll("&quot;", '"')
      .replaceAll("&apos;", "'"),
    lastmod: match[2],
  }));
}

test("GET /sitemap-google.xml serves curated Google-only URLs, filters non-comparable products, and separates list lastmod", async (context) => {
  let articlesPayload = { items: [], total: 0, page: 1, page_size: 100 };
  context.mock.method(globalThis, "fetch", async (url) => {
    const parsed = new URL(String(url));
    const path = parsed.pathname;
    if (path.endsWith("/articles")) return Response.json(articlesPayload);
    if (path === "/api/v1/catalog/sitemap") {
      return Response.json({
        snapshot_id: 99,
        snapshot_at: "2026-12-22T12:00:00.000Z",
        shop_tokens: ["0000", "AI16888", "AI16888"],
        items: [
          {
            slug: "chatgpt-plus",
            brand: "OpenAI",
            last_updated_at: "2026-12-22T11:30:00.000Z",
            comparable_offer_count: 15,
            sources: {
              ldxp: { offer_count: 10, last_updated_at: "2026-12-22T11:30:00.000Z" },
              "16688": { offer_count: 5, last_updated_at: "2026-12-22T11:00:00.000Z" },
            },
          },
          {
            slug: "claude-pro",
            brand: "Claude",
            last_updated_at: "2026-12-22T10:00:00.000Z",
            comparable_offer_count: 3,
            sources: {
              kmdian: { offer_count: 3, last_updated_at: "2026-12-22T10:00:00.000Z" },
            },
          },
          {
            slug: "non-comparable-only",
            brand: "OpenAI",
            last_updated_at: "2026-12-22T11:45:00.000Z",
            comparable_offer_count: 0,
            sources: {
              ldxp: { offer_count: 4, last_updated_at: "2026-12-22T11:45:00.000Z" },
            },
          },
        ],
      });
    }
    if (path === "/api/v1/meta") {
      return Response.json({
        source_platforms: [{ id: "ldxp", label: "链动小铺" }, { id: "16688", label: "16688" }, { id: "kmdian", label: "卡密小店" }],
        relay_station_count: 12,
        relay_hub_enabled: true,
        advertise_enabled: true,
      });
    }
    if (path === "/api/v1/skills") {
      const page = Number(parsed.searchParams.get("page") || "1");
      if (page === 1) {
        return Response.json({
          total: 2,
          items: [{ slug: "pelican-benchmark", kind: "article", updated_at: "2026-12-20T08:00:00.000Z" }],
        });
      }
      return Response.json({
        total: 2,
        items: [{ slug: "agent-browser-skill", kind: "skill", updated_at: "2026-12-21T09:00:00.000Z" }],
      });
    }
    return new Response("not found", { status: 404 });
  });

  const response = await getGoogleSitemap();
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("content-type"), "application/xml; charset=utf-8");
  const xml = await response.text();
  assert.match(xml, /^<\?xml version="1\.0" encoding="UTF-8"\?>/);
  assert.match(xml, /<urlset xmlns="http:\/\/www\.sitemaps\.org\/schemas\/sitemap\/0\.9">/);

  const entries = extractEntries(xml);
  const byUrl = new Map(entries.map((entry) => [entry.url, entry]));
  const urls = entries.map((entry) => entry.url);
  assert.equal(new Set(urls).size, urls.length, "Google sitemap must not emit duplicate URLs");

  // Required included groups
  for (const expected of [
    SITE_URL,
    `${SITE_URL}/products`,
    `${SITE_URL}/compare`,
    `${SITE_URL}/brands/openai`,
    `${SITE_URL}/brands/claude`,
    `${SITE_URL}/products/chatgpt-plus`,
    `${SITE_URL}/products/claude-pro`,
    `${SITE_URL}/relays`,
    `${SITE_URL}/tools`,
    `${SITE_URL}/tools/2fa`,
    `${SITE_URL}/tools/json-to-cockpit`,
    `${SITE_URL}/tools/cost-calculator`,
    `${SITE_URL}${SKILLS_CATEGORY_HREF}`,
    `${SITE_URL}/skills`,
    `${SITE_URL}/skills/pelican-benchmark`,
    `${SITE_URL}/skills/agent-browser-skill`,
    `${SITE_URL}/guides`,
    `${SITE_URL}/shops/submit`,
  ]) {
    assert.ok(byUrl.has(expected), `expected Google sitemap to include ${expected}`);
  }

  for (const tool of AI_TOOLS) {
    assert.ok(byUrl.has(`${SITE_URL}${toolPath(tool.id)}`), `missing tool page ${tool.id}`);
  }
  for (const [brand, guide] of Object.entries(brandGuides)) {
    const entry = byUrl.get(`${SITE_URL}/guides/brands/${encodeURIComponent(brand)}`);
    assert.ok(entry);
    assert.equal(entry.lastmod, new Date(guide.lastReviewedAt).toISOString());
  }
  for (const slug of Object.keys(productGuides)) {
    assert.ok(byUrl.has(`${SITE_URL}/guides/products/${encodeURIComponent(slug)}`));
  }
  for (const type of Object.keys(deliveryGuides)) {
    assert.ok(byUrl.has(`${SITE_URL}/guides/delivery/${encodeURIComponent(type)}`));
  }
  for (const slug of Object.keys(generalGuides)) {
    assert.ok(byUrl.has(`${SITE_URL}/guides/${encodeURIComponent(slug)}`));
  }
  for (const slug of Object.keys(workflowGuides)) {
    assert.ok(byUrl.has(`${SITE_URL}/guides/workflows/${encodeURIComponent(slug)}`));
  }

  // Products with only non-comparable offers are excluded to avoid submitting noindex pages
  assert.ok(!byUrl.has(`${SITE_URL}/products/non-comparable-only`));

  // Excluded bloat groups
  for (const forbidden of [
    `${SITE_URL}/shops`,
    `${SITE_URL}/shops/0000`,
    `${SITE_URL}/shops/AI16888`,
    `${SITE_URL}/sources`,
    `${SITE_URL}/sources/ldxp`,
    `${SITE_URL}/sources/ldxp/products/chatgpt-plus`,
    `${SITE_URL}/watchlist`,
    `${SITE_URL}/alerts?view=drops`,
    `${SITE_URL}/articles`,
    `${SITE_URL}/reports`,
    `${SITE_URL}/tools/skills`,
  ]) {
    assert.ok(!byUrl.has(forbidden), `Google sitemap must exclude ${forbidden}`);
  }

  // /skills reflects article updates only; /tools?category=skills reflects skill updates only
  assert.equal(byUrl.get(`${SITE_URL}/skills`).lastmod, "2026-12-20T08:00:00.000Z");
  assert.equal(byUrl.get(`${SITE_URL}${SKILLS_CATEGORY_HREF}`).lastmod, "2026-12-21T09:00:00.000Z");

  // Static tools and submit page do not stamp unrelated dates
  assert.equal(byUrl.get(`${SITE_URL}/shops/submit`).lastmod, undefined);
  assert.equal(byUrl.get(`${SITE_URL}/tools/json-to-cockpit`).lastmod, undefined);

  // When published site articles exist, include /articles and article detail pages
  articlesPayload = {
    items: [{ slug: "ai-pricing-study", updated_at: "2026-12-22T06:00:00.000Z" }],
    total: 1,
    page: 1,
    page_size: 100,
  };
  const withArticlesUrls = extractEntries(await (await getGoogleSitemap()).text()).map((entry) => entry.url);
  assert.ok(withArticlesUrls.includes(`${SITE_URL}/articles`));
  assert.ok(withArticlesUrls.includes(`${SITE_URL}/articles/ai-pricing-study`));
});

test("GET /sitemap-google.xml fails fast on page 1 when skills total exceeds 50,000", async (context) => {
  let skillCalls = 0;
  context.mock.method(globalThis, "fetch", async (url) => {
    const path = new URL(String(url)).pathname;
    if (path.endsWith("/articles")) return Response.json({ items: [], total: 0, page: 1, page_size: 100 });
    if (path === "/api/v1/catalog/sitemap") return Response.json({ snapshot_id: 1, snapshot_at: null, shop_tokens: [], items: [] });
    if (path === "/api/v1/meta") return Response.json({ source_platforms: [], relay_station_count: 0, relay_hub_enabled: false });
    if (path === "/api/v1/skills") {
      skillCalls += 1;
      return Response.json({
        total: 50001,
        items: [{ slug: "item-1", kind: "article", updated_at: "2026-12-20T08:00:00.000Z" }],
      });
    }
    return new Response("not found", { status: 404 });
  });

  await assert.rejects(() => getGoogleSitemap(), /exceeds supported size/);
  assert.equal(skillCalls, 1, "must abort on page 1 without fetching subsequent pages");
});

test("renderSitemapXml properly escapes XML special characters in URLs", () => {
  const xml = renderSitemapXml([{ url: "https://ai.pricememo.cn/tools?category=skills&view=card" }]);
  assert.match(xml, /<loc>https:\/\/ai\.pricememo\.cn\/tools\?category=skills&amp;view=card<\/loc>/);
});

test("robots.txt allows ?page= pagination crawling while keeping filter-explosion disallows", () => {
  const robotsFn = robots.default || robots;
  const config = robotsFn();
  const disallow = Array.isArray(config.rules) ? config.rules.flatMap((r) => r.disallow || []) : config.rules.disallow || [];
  assert.ok(!disallow.includes("/*?*page="), "robots.txt must not block ?page= pagination links");
  assert.ok(disallow.includes("/*?*in_stock="));
  assert.ok(disallow.includes("/*?*source_platform="));
  assert.ok(disallow.includes("/*?*q="));
  assert.equal(config.sitemap, `${SITE_URL}/sitemap.xml`);
});

test("excluded routes emit googleBot noindex while preserving layout robots inheritance and pagination boundaries", async (context) => {
  let articlesTotal = 0;
  context.mock.method(globalThis, "fetch", async (url) => {
    const path = new URL(String(url)).pathname;
    if (path.endsWith("/api/v1/shops/demo")) {
      return Response.json({
        token: "demo",
        name: "演示小铺",
        source_platform_label: "链动小铺",
        offer_count: 45,
        products: [{ slug: "chatgpt-plus", display_name: "ChatGPT Plus", offer_count: 10 }],
      });
    }
    if (path.endsWith("/api/v1/products/chatgpt-plus")) {
      return Response.json({
        slug: "chatgpt-plus",
        display_name: "ChatGPT Plus",
        offer_count: 8,
        source_count: 4,
        in_stock_count: 6,
      });
    }
    if (path.endsWith("/articles")) {
      return Response.json({
        items: articlesTotal > 0 ? [{ slug: "post-1", updated_at: "2026-12-22T00:00:00Z" }] : [],
        total: articlesTotal,
        page: 1,
        page_size: 24,
      });
    }
    return new Response("not found", { status: 404 });
  });

  // Shops detail: page 1 keeps Bing/Baidu indexable, Googlebot noindex; page 2 & out-of-range page are noindex for all engines
  const shopPage1 = await shopDetailMetadata({ params: Promise.resolve({ token: "demo" }), searchParams: Promise.resolve({}) });
  assert.equal(shopPage1.alternates.canonical, `${SITE_URL}/shops/demo`);
  assert.equal(shopPage1.robots.index, true);
  assert.equal(shopPage1.robots.follow, true);
  assert.deepEqual(shopPage1.robots.googleBot, { index: false, follow: true });

  for (const page of ["1", "2", "999"]) {
    const shopPaginated = await shopDetailMetadata({ params: Promise.resolve({ token: "demo" }), searchParams: Promise.resolve({ page }) });
    assert.equal(shopPaginated.alternates.canonical, `${SITE_URL}/shops/demo`);
    assert.equal(shopPaginated.robots.index, false);
    assert.equal(shopPaginated.robots.follow, true);
    assert.deepEqual(shopPaginated.robots.googleBot, { index: false, follow: true });
  }

  // Shops directory
  const shopsPage1 = await shopsIndexMetadata({ searchParams: Promise.resolve({}) });
  assert.equal(shopsPage1.robots.index, true);
  assert.deepEqual(shopsPage1.robots.googleBot, { index: false, follow: true });
  const shopsPage2 = await shopsIndexMetadata({ searchParams: Promise.resolve({ page: "2" }) });
  assert.equal(shopsPage2.robots.index, false);
  assert.equal(shopsPage2.robots.follow, true);

  // Sources index, source detail, and source x product (including ?page=2)
  assert.equal(sourcesIndexMetadata.robots.index, true);
  assert.deepEqual(sourcesIndexMetadata.robots.googleBot, { index: false, follow: true });

  const sourcePage1 = await sourceDetailMetadata({ params: Promise.resolve({ source: "ldxp" }), searchParams: Promise.resolve({}) });
  assert.equal(sourcePage1.robots.index, true);
  assert.deepEqual(sourcePage1.robots.googleBot, { index: false, follow: true });
  const sourcePage2 = await sourceDetailMetadata({ params: Promise.resolve({ source: "ldxp" }), searchParams: Promise.resolve({ page: "2" }) });
  assert.equal(sourcePage2.robots.index, false);
  assert.equal(sourcePage2.robots.follow, true);

  const srcProdClean = await sourceProductMetadata({ params: Promise.resolve({ source: "ldxp", slug: "chatgpt-plus" }), searchParams: Promise.resolve({}) });
  assert.equal(srcProdClean.robots.index, true);
  assert.deepEqual(srcProdClean.robots.googleBot, { index: false, follow: true });
  const srcProdPage2 = await sourceProductMetadata({ params: Promise.resolve({ source: "ldxp", slug: "chatgpt-plus" }), searchParams: Promise.resolve({ page: "2" }) });
  assert.equal(srcProdPage2.robots.index, false);
  assert.equal(srcProdPage2.robots.follow, true);
  assert.deepEqual(srcProdPage2.robots.googleBot, { index: false, follow: true });

  // Watchlist & Alerts
  assert.equal(watchlistMetadata.robots.index, true);
  assert.deepEqual(watchlistMetadata.robots.googleBot, { index: false, follow: true });
  const alertsDrops = await alertsMetadata({ searchParams: Promise.resolve({ view: "drops" }) });
  assert.equal(alertsDrops.robots.index, true);
  assert.deepEqual(alertsDrops.robots.googleBot, { index: false, follow: true });

  // Articles: empty page 1 blocks Googlebot only; populated page 1 inherits layout robots; page 2 is noindex
  const articlesEmpty = await articlesMetadata({ searchParams: Promise.resolve({}) });
  assert.equal(articlesEmpty.alternates.canonical, `${SITE_URL}/articles`);
  assert.equal(articlesEmpty.robots.index, true);
  assert.deepEqual(articlesEmpty.robots.googleBot, { index: false, follow: true });

  articlesTotal = 1;
  const articlesPopulated = await articlesMetadata({ searchParams: Promise.resolve({}) });
  assert.equal(articlesPopulated.alternates.canonical, `${SITE_URL}/articles`);
  assert.equal(articlesPopulated.robots, undefined, "populated /articles page 1 should inherit RootLayout googleBot preview directives");

  const articlesPage2 = await articlesMetadata({ searchParams: Promise.resolve({ page: "2" }) });
  assert.equal(articlesPage2.alternates.canonical, `${SITE_URL}/articles`);
  assert.deepEqual(articlesPage2.robots, { index: false, follow: true });

  // Corrections: canonical page 1 inherits layout robots; 401/402 boundaries stay noindex, follow
  const correctionsPage1 = await correctionsMetadata({ searchParams: Promise.resolve({}) });
  assert.equal(correctionsPage1.alternates.canonical, "/corrections");
  assert.equal(correctionsPage1.robots, undefined, "canonical /corrections page 1 should inherit RootLayout googleBot preview directives");
  for (const page of ["2", "401", "402"]) {
    const correctionsPaginated = await correctionsMetadata({ searchParams: Promise.resolve({ page }) });
    assert.equal(correctionsPaginated.alternates.canonical, "/corrections");
    assert.deepEqual(correctionsPaginated.robots, { index: false, follow: true });
  }

  // Skills & Tools?category=skills paginated page 2 remain crawlable (follow: true) and noindex
  const skillsPage2 = await skillsIndexMetadata({ searchParams: Promise.resolve({ page: "2" }) });
  assert.deepEqual(skillsPage2.robots, { index: false, follow: true });
  const toolsSkillsPage2 = await toolsMetadata({ searchParams: Promise.resolve({ category: "skills", page: "2" }) });
  assert.deepEqual(toolsSkillsPage2.robots, { index: false, follow: true });

  // Shop submit remains indexable by Google (explicitly kept in Google sitemap)
  assert.equal(shopSubmitMetadata.robots, undefined);
});
