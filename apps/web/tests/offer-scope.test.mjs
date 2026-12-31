import assert from "node:assert/strict";
import test from "node:test";
import { promises as fs } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";

import { filterValues, offerQuery } from "../components/product-workspace.tsx";
import { OfferScopeControls } from "../components/offer-scope-controls.tsx";
import { hasNarrowingFilters, ProductCatalogPage } from "../components/product-catalog-page.tsx";
import { scheduleCatalogRecovery } from "../components/catalog-timeout-recovery.tsx";
import { BRAND_TABS, PRODUCT_TABS, ALL_PRODUCTS } from "../lib/catalog.ts";
import { buildSearchHref } from "../lib/search.ts";
import RelaysPage from "../app/relays/page.tsx";
import { generateMetadata as productMetadata } from "../app/products/[slug]/page.tsx";
import { generateMetadata as filteredMetadata } from "../app/products/page.tsx";
import { generateMetadata as brandMetadata } from "../app/brands/[slug]/page.tsx";

test("offer scope defaults to directly comparable offers", () => {
  const query = offerQuery({});
  assert.equal(query.get("comparable"), "true");
  assert.equal(filterValues({}).comparable, "true");
});

test("包含相关商品 widens the API scope to every offer instead of only non-comparable ones", () => {
  // Sending comparable=false to the API would return *only* relays / pools /
  // trial accounts, which is never what the "包含相关商品" option promises.
  const query = offerQuery({ comparable: "false", in_stock: "true" });
  assert.equal(query.has("comparable"), false);
  assert.equal(query.get("in_stock"), "true");
  // The select still shows the widened option.
  assert.equal(filterValues({ comparable: "false" }).comparable, "false");
});

test("narrowing filters are detected independently of the comparable scope", () => {
  assert.equal(hasNarrowingFilters({}), false);
  assert.equal(hasNarrowingFilters({ comparable: "false" }), false);
  assert.equal(hasNarrowingFilters({ delivery_type: "relay_api" }), true);
  assert.equal(hasNarrowingFilters({ in_stock: "true" }), true);
  assert.equal(hasNarrowingFilters({ source_platform: "ldxp" }), true);
  assert.equal(hasNarrowingFilters({ q: "Max5x" }), true);
  assert.equal(hasNarrowingFilters({ q: " \u200b " }), false);
});

test("catalog filtering retains search, source, brand and offer filters", async (context) => {
  const calls = [];
  context.mock.method(globalThis, "fetch", async (url) => {
    calls.push(String(url));
    return new Response(JSON.stringify(
      String(url).includes("/meta")
        ? { platforms: [], brands: [], source_platforms: [], product_types: [], tags: [] }
        : { items: [], total: 0, page: 1, page_size: 30 }
    ), { status: 200 });
  });
  const tree = await ProductCatalogPage({ rawParams: { brand: "Claude", source_platform: "16688", in_stock: "true", period: "one_month", q: "Max" } });
  const nodes = catalogDescendants(tree);
  const filters = nodes.find((node) => node.type?.name === "OfferScopeControls");
  assert.ok(filters);
  assert.equal(filters.props.hiddenFields.source_platform, "16688");
  assert.equal(filters.props.hiddenFields.brand, "Claude");
  assert.equal(filters.props.hiddenFields.q, "Max");
  assert.equal(filters.props.values.in_stock, "true");
  assert.equal(filters.props.values.period, "one_month");
  const request = new URL(calls.find((url) => url.includes("/catalog/groups")));
  for (const [key, value] of Object.entries({ brand: "Claude", source_platform: "16688", in_stock: "true", period: "one_month", q: "Max" })) {
    assert.equal(request.searchParams.get(key), value);
  }
});

test("catalog and product search submission and clearing retain the current scope", () => {
  for (const action of ["/products", "/products/claude-pro"]) {
    const hiddenFields = { q: "Max 微风", source_platform: "16688", ...(action === "/products" ? { brand: "Claude" } : {}) };
    const values = filterValues({ comparable: "false", in_stock: "true", period: "one_month", min_price: "25" });
    const nodes = catalogDescendants(OfferScopeControls({ action, values, hiddenFields, resetHref: "/products?q=Max" }));
    const search = nodes.find((node) => node.type?.name === "SearchBox");
    assert.ok(search);
    assert.equal(search.props.defaultValue, "Max 微风");
    const href = buildSearchHref(search.props.action, "", search.props.filters);
    const url = assertCatalogScope({ props: { href } }, { source_platform: "16688", comparable: "false", in_stock: "true", period: "one_month", min_price: "25" });
    assert.equal(url.pathname, action);
    assert.equal(url.searchParams.has("q"), false);
    assert.equal(url.searchParams.get("brand"), action === "/products" ? "Claude" : null);
  }
  const unfiltered = catalogDescendants(OfferScopeControls({ action: "/products", values: filterValues({}), resetHref: "/products" }));
  assert.equal(unfiltered.find((node) => node.type?.name === "SearchBox")?.props.defaultValue, "");
});

test("account and recharge switches retain scope and the detailed filter retains the account group", () => {
  for (const action of ["/products", "/brands/claude", "/products/claude-pro"]) {
    const values = filterValues({ delivery_type: "account", period: "one_month", in_stock: "true" });
    const tree = OfferScopeControls({ action, values, hiddenFields: { q: "微风", source_platform: "16688" }, resetHref: action, explicitComparable: true });
    const nodes = catalogDescendants(tree);
    const links = catalogDescendants(nodes.find((node) => node.props?.className === "offer-delivery-switch"))
      .filter((node) => typeof node.props?.href === "string");
    assert.deepEqual(links.map((link) => link.props.children), ["全部", "账号", "代充"]);
    assert.equal(links[1].props["aria-current"], "page");
    for (const [index, delivery] of ["", "account", "subscription_recharge"].entries()) {
      const url = assertCatalogScope(links[index], { comparable: "true", period: "one_month", in_stock: "true", q: "微风", source_platform: "16688" });
      assert.equal(url.pathname, action);
      assert.equal(url.searchParams.get("delivery_type") || "", delivery);
    }
    const form = nodes.find((node) => node.type?.name === "FilterForm");
    const select = catalogDescendants(form.type(form.props)).find((node) => node.type === "select" && node.props.name === "delivery_type");
    assert.equal(select.props.defaultValue, "account");
    const options = catalogDescendants(select).filter((node) => node.type === "option").map((node) => node.props.value);
    for (const delivery of ["account", "finished_account", "semi_finished_account"]) assert.ok(options.includes(delivery));
    assert.equal(offerQuery({ delivery_type: "account" }).get("delivery_type"), "account");
  }
});

test("every brand has a scoped search in the filter toolbar", async (context) => {
  context.mock.method(globalThis, "fetch", async (url) => new Response(JSON.stringify(
    String(url).includes("/meta") ? mockCatalogMetadata() : { items: [], total: 0, page: 1, page_size: 30 }
  ), { status: 200 }));
  for (const brand of ["", ...BRAND_TABS]) {
    const page = await ProductCatalogPage({ rawParams: { brand } });
    const filters = catalogDescendants(page).find((node) => node.type?.name === "OfferScopeControls");
    const search = catalogDescendants(OfferScopeControls(filters.props)).find((node) => node.type?.name === "SearchBox");
    assert.ok(search, `${brand || "all brands"} must have a search field`);
    assert.equal(search.props.filters.brand || "", brand);
    assert.equal(search.props.action, "/products");
    const brandLink = catalogLink(catalogDescendants(page), (url) => url.pathname === "/brands/claude");
    assert.equal(new URL(brandLink.props.href, "https://example.test").search, "");
  }
});

test("智谱 is no longer a public brand tab and 中转站 is not a crawled brand", () => {
  assert.equal(BRAND_TABS.includes("智谱"), false);
  assert.equal(BRAND_TABS.includes("中转站"), false);
  assert.equal(Object.keys(PRODUCT_TABS).includes("智谱"), false);
  assert.equal(ALL_PRODUCTS.some((product) => product.slug.startsWith("zhipu-")), false);
});

test("catalog relay tab and static relay entry share the snapshot while view selection stays local", async (context) => {
  context.mock.method(globalThis, "fetch", () => { throw new Error("Relay directory must use its snapshot"); });
  context.mock.method(fs, "stat", async () => ({ size: 200, mtimeMs: 1, ino: 1 }));
  context.mock.method(fs, "readFile", async () => Buffer.from(JSON.stringify({
    schema_version: "pricememo.relays.v1", revision: "a".repeat(32), generated_at: new Date().toISOString(),
    relays: { enabled: true, total: 1, items: [{ id: 42, name: "Snapshot relay" }] },
    sponsors: { enabled: true, items: [] }, advertise_enabled: false,
  })));
  const catalog = await ProductCatalogPage({ rawParams: { brand: "中转站", view: "card", in_stock: "true" } });
  const shortcut = await (RelaysPage.default || RelaysPage)({ searchParams: { then() { throw new Error("Server searchParams would disable ISR"); } } });
  assert.equal(catalog.type.name, "RelayCatalogPage");
  assert.equal(shortcut.type.name, "RelayCatalogPage");
  function descendants(node) {
    if (!node || typeof node !== "object") return [];
    return [node, ...[node.props?.children].flat(Infinity).flatMap(descendants)];
  }
  for (const entry of [catalog, shortcut]) {
    const nodes = descendants(await entry.type(entry.props));
    const directory = nodes.find((node) => node.type?.name === "RelayDirectory");
    assert.equal(directory?.props.stations[0].id, 42);
    assert.equal(directory?.props.initialView, entry === catalog ? "card" : "list");
    assert.equal(directory?.props.revision, "a".repeat(32));
  }
});

const widenedCatalogScope = {
  brand: "Claude",
  source_platform: "independent",
  comparable: "false",
  in_stock: "true",
  delivery_type: "finished_account",
  period: "one_month",
  warranty: "covered",
  auto_delivery: "false",
  updated_within_hours: "24",
  min_price: "25.50",
  max_price: "100",
  q: "Max 微风",
};

function catalogDescendants(node) {
  if (!node || typeof node !== "object") return [];
  // Render the server layout so its navigation slot is checked in the same
  // tree as the quote controls, regardless of the selected brand composition.
  if (node.type?.name === "BrandCatalogFrame") return catalogDescendants(node.type(node.props));
  if (node.type?.name === "OfferScopeControls") return [node, ...catalogDescendants(node.type(node.props))];
  return [node, ...[node.props?.children].flat(Infinity).flatMap(catalogDescendants)];
}

function catalogLink(nodes, predicate) {
  return nodes.find((node) => typeof node.props?.href === "string" && predicate(new URL(node.props.href, "https://example.test")));
}

function assertCatalogScope(link, expected) {
  assert.ok(link, "expected a catalog navigation link");
  const url = new URL(link.props.href, "https://example.test");
  for (const [key, value] of Object.entries(expected)) {
    assert.equal(url.searchParams.get(key), value, `${url.pathname} must retain ${key}`);
  }
  return url;
}

function mockCatalogMetadata() {
  return {
    platforms: [], brands: [], product_types: [], tags: [],
    source_platforms: [{ id: "independent", label: "独立站点" }, { id: "16688", label: "16688" }],
  };
}

test("the catalog renders a sponsor only when the placement returns an active campaign", async (context) => {
  const campaign = { id: 7, sponsor_name: "Example", placement: "catalog_top", title: "Example campaign" };
  let ads = [];
  context.mock.method(globalThis, "fetch", async (url) => {
    const path = new URL(String(url)).pathname;
    if (path.endsWith("/meta")) return Response.json({ ...mockCatalogMetadata(), ad_slots_enabled: true, advertise_enabled: true });
    if (path.endsWith("/ads")) return Response.json({ enabled: true, items: ads });
    return Response.json({ items: [], total: 0 });
  });
  const nodes = async () => catalogDescendants(await ProductCatalogPage({ rawParams: {} }));
  const empty = await nodes();
  assert.equal(empty.filter((node) => node.type === "h1").length, 1);
  assert.ok(!empty.some((node) => node.props?.["data-placement"] === "catalog_top"));
  assert.ok(!catalogLink(empty, (url) => url.pathname === "/advertise"));
  ads = [campaign];
  const placement = (await nodes()).find((node) => node.props?.items?.[0]?.placement === "catalog_top");
  assert.equal(placement?.props.items[0].id, campaign.id);
});

test("KMDian takes the first platform position and exclusively sponsors its own filtered views", async (context) => {
  const placements = [];
  const requests = [];
  const campaign = {
    id: 13, placement: "shop_submit", sponsor_name: "卡密小店", title: "专业数字卡密自动交易服务",
    description: "专属费率\n新商户权益", link_url: "https://m.kmdian.com/register?ref=PRICEMEMORY",
    image_url: "/sponsors/kmdian.svg", cta_text: "立即注册 · 免费获得流量曝光",
  };
  const other = { ...campaign, id: 14, sponsor_name: "Other", title: "Another campaign", link_url: "https://notkmdian.com/" };
  const meta = mockCatalogMetadata();
  meta.source_platforms.push({ id: "kmdian", label: "卡密小店" });
  let live = [campaign];
  let enabled = true;
  context.mock.method(globalThis, "fetch", async (request, options) => {
    const url = new URL(request);
    if (url.pathname.endsWith("/meta")) return Response.json(meta);
    if (url.pathname.endsWith("/ads")) {
      const placement = url.searchParams.get("placement");
      placements.push(placement);
      if (placement === "shop_submit") {
        assert.equal(url.searchParams.get("sponsor_domain"), "kmdian.com");
        assert.equal(options.cache, "no-store");
        return Response.json({ enabled, items: live });
      }
      return Response.json({ enabled, items: [{ ...other, placement }] });
    }
    requests.push(url);
    if (url.pathname.endsWith("/products/chatgpt-plus")) {
      return Response.json({ slug: "chatgpt-plus", brand: "OpenAI", display_name: "ChatGPT Plus", offer_group_count: 1 });
    }
    return Response.json({ items: [{ fingerprint: "test" }], total: 1, snapshot_id: 2 });
  });
  const selected = { source_platform: "kmdian", in_stock: "true" };
  for (const props of [{}, { catalogBrand: "Claude" }, { productSlug: "chatgpt-plus" }]) {
    placements.length = 0;
    requests.length = 0;
    const nodes = catalogDescendants(await ProductCatalogPage({ ...props, rawParams: selected }));
    const quoteUrl = requests.find((url) => url.pathname === (props.productSlug ? "/api/v1/products/chatgpt-plus" : "/api/v1/catalog/groups"));
    assert.ok(quoteUrl);
    for (const [key, value] of Object.entries(selected)) assert.equal(quoteUrl.searchParams.get(key), value);
    if (props.catalogBrand) assert.equal(quoteUrl.searchParams.get("brand"), props.catalogBrand);
    const workspace = nodes.find((node) => node.type?.name === "ProductWorkspace");
    const header = (workspace || nodes.find((node) => node.type?.name === "OfferScopeControls")).props.toolbarHeader;
    const headerNodes = catalogDescendants(header);
    const links = headerNodes.filter((node) => node.props?.href);
    assert.deepEqual(links.map((link) => new URL(link.props.href, "https://example.test").searchParams.get("source_platform")), [null, "kmdian", "independent", "16688"]);
    assert.equal(links[1].props["aria-current"], "page");
    assert.equal(links[1].props.prefetch, false);
    assertCatalogScope(links[1], selected);
    const tab = renderToStaticMarkup(links[1]);
    assert.match(tab, /kmdian\.svg/);
    assert.match(tab, /卡密小店/);
    assert.doesNotMatch(tab, /赞助/);
    assert.deepEqual(placements, ["shop_submit"]);
    const cards = headerNodes.filter((node) => node.type?.name === "SponsorCard");
    assert.equal(cards.length, 1);
    const contents = catalogDescendants(cards[0].type(cards[0].props));
    const cta = contents.find((node) => node.props?.className === "sponsor-cta");
    assert.equal(cta.props.id, campaign.id);
    assert.equal(cta.props.href, campaign.link_url);
    assert.equal(cta.props.ariaLabel, `${campaign.cta_text} · ${campaign.sponsor_name}`);
    assert.equal(contents.find((node) => node.props?.className === "sponsor-cta-full").props.children, campaign.cta_text);
    assert.equal(contents.find((node) => node.props?.className === "sponsor-cta-short").props.children, "立即注册");
    assert.ok(contents.some((node) => node.props?.className === "sponsor-disclosure" && node.props.children === "赞助"));
    const html = renderToStaticMarkup(header);
    assert.match(html, /sponsor-intake/);
    assert.match(html, /专属费率<span class="sponsor-extra">\s*新商户权益/);
    assert.match(html, /data-ad-id="13"/);
    assert.match(html, /ref=PRICEMEMORY/);
    assert.match(html, /nofollow sponsored/);
    assert.doesNotMatch(html, /directory-sponsor-desktop|Another campaign/);
    const quotes = workspace || nodes.find((node) => node.type?.name === "OfferGroupTable");
    assert.equal(quotes.props.contextAds.toolbar, undefined);
    assert.equal(quotes.props.contextAds.detail[0].id, 13);
  }
  placements.length = 0;
  const restored = catalogDescendants(await ProductCatalogPage({ rawParams: { source_platform: "16688" } }));
  assert.ok(restored.some((node) => node.props?.items?.[0]?.placement === "catalog_top"));
  assert.deepEqual(placements, ["catalog_top"]);
  const assertNoBanner = async () => {
    const empty = catalogDescendants(await ProductCatalogPage({ rawParams: selected }));
    assert.ok(!empty.some((node) => node.type?.name === "SponsorCard" || node.type?.name === "SponsorGroup"));
    const quotes = empty.find((node) => node.type?.name === "OfferGroupTable");
    assert.equal(quotes.props.contextAds.toolbar, undefined);
    assert.equal(quotes.props.contextAds.detail, undefined);
  };
  live = [];
  await assertNoBanner();
  live = [{ ...campaign, link_url: "https://notkmdian.com/" }];
  await assertNoBanner();
  live = [{ ...campaign, sponsor_name: "KMDian", title: "New campaign title" }];
  enabled = false;
  await assertNoBanner();
  enabled = true;
  meta.ad_slots_enabled = false;
  placements.length = 0;
  const renewed = catalogDescendants(await ProductCatalogPage({ rawParams: selected }));
  const current = renewed.find((node) => node.type?.name === "SponsorCard");
  assert.deepEqual(current.props.item, live[0]);
  assert.deepEqual(placements, ["shop_submit"]);
});

test("brand, source and product navigation retain the widened scope and intersecting filters", async (context) => {
  context.mock.method(globalThis, "fetch", async (url) => new Response(JSON.stringify(
    String(url).includes("/meta")
      ? mockCatalogMetadata()
      : { items: [], total: 0, snapshot_id: 42, offer_total: 0, in_stock_count: 0, comparable_offer_count: 0, trusted_offer_count: 0, last_updated_at: null, snapshot_at: null }
  ), { status: 200 }));

  const nodes = catalogDescendants(await ProductCatalogPage({ rawParams: widenedCatalogScope }));
  const brandLink = catalogLink(nodes, (url) => url.pathname === "/brands/gemini");
  const { brand: currentBrand, ...brandScope } = widenedCatalogScope;
  assertCatalogScope(brandLink, brandScope);

  const sourceLink = catalogLink(nodes, (url) => url.pathname === "/products" && url.searchParams.get("source_platform") === "16688");
  assertCatalogScope(sourceLink, { ...widenedCatalogScope, source_platform: "16688" });

  const productLink = catalogLink(nodes, (url) => url.pathname === "/products/claude-pro");
  const { brand, ...productScope } = widenedCatalogScope;
  assertCatalogScope(productLink, productScope);
});

test("catalog failure retry retains the complete current scope", async (context) => {
  context.mock.method(globalThis, "fetch", async (url) => {
    if (String(url).includes("/meta")) return new Response(JSON.stringify(mockCatalogMetadata()), { status: 200 });
    return new Response("catalog temporarily unavailable", { status: 503 });
  });

  const nodes = catalogDescendants(await ProductCatalogPage({ rawParams: widenedCatalogScope }));
  const alert = nodes.find((node) => node.props?.role === "alert");
  assert.ok(alert, "catalog failure must expose an error state");
  assert.ok(!nodes.some((node) => node.type?.name === "CatalogTimeoutRecovery"));
  const retryLink = catalogLink(catalogDescendants(alert), (url) => url.pathname === "/brands/claude");
  const { brand, ...scope } = widenedCatalogScope;
  assertCatalogScope(retryLink, scope);
});

test("catalog recovery waits for visibility, refreshes once and cancels on navigation", () => {
  const original = { window: globalThis.window, document: globalThis.document };
  const page = Object.assign(new EventTarget(), { visibilityState: "hidden" });
  let timer;
  const location = { origin: "https://example.test", pathname: "/products", search: "?q=Plus&source_platform=16688" };
  const browser = Object.assign(new EventTarget(), {
    location,
    setTimeout(fn) { timer = fn; return 1; },
    clearTimeout() { timer = null; },
  });
  globalThis.window = browser;
  globalThis.document = page;
  let attempts = 0;
  const schedule = () => scheduleCatalogRecovery(() => { attempts += 1; });
  try {
    const cleanup = schedule();
    timer();
    assert.equal(attempts, 0);
    location.hash = "#page-content";
    page.visibilityState = "visible";
    page.dispatchEvent(new Event("visibilitychange"));
    page.dispatchEvent(new Event("visibilitychange"));
    assert.equal(attempts, 1);
    cleanup();
    const unmount = schedule();
    const unmounted = timer;
    unmount();
    assert.equal(timer, null);
    unmounted();
    assert.equal(attempts, 1);
    for (const [kind, selector] of [["click", "a[href]"], ["click", ".search-clear"], ["submit", ""], ["change", "select[name=sort]"]]) {
      page.closest = (key) => key === selector ? { pathname: "/products", search: "", hasAttribute: () => false } : null;
      page.matches = (key) => key === selector;
      const cancel = schedule();
      const stale = timer;
      page.dispatchEvent(new Event(kind));
      stale();
      assert.equal(attempts, 1, kind);
      cancel();
    }
    schedule();
    location.search = "?q=Plus";
    timer();
    assert.equal(attempts, 1);
    page.closest = () => null;
    page.matches = () => false;
    schedule();
    page.dispatchEvent(new Event("click"));
    page.dispatchEvent(new Event("change"));
    for (const link of [
      { ...location, hash: "#section", hasAttribute: () => false },
      { target: "separate", hasAttribute: () => false },
      { hasAttribute: (attr) => attr === "download" },
    ]) {
      page.closest = (key) => key === "a[href]" ? link : null;
      page.dispatchEvent(new Event("click"));
    }
    timer();
    assert.equal(attempts, 2);
  } finally {
    for (const [k, v] of Object.entries(original)) {
      if (v === undefined) delete globalThis[k];
      else globalThis[k] = v;
    }
  }
});

test("a busy quote reader keeps the product route distinct from a missing product", async (context) => {
  let status = 503;
  const calls = [];
  context.mock.method(globalThis, "fetch", async (url) => {
    if (String(url).includes("/meta")) return Response.json(mockCatalogMetadata());
    calls.push(new URL(url));
    if (status === 0) throw new DOMException("busy", "TimeoutError");
    return new Response(null, { status, headers: { "Retry-After": "6" } });
  });
  const productSlug = "claude-pro";
  const rawParams = { q: "Max", source_platform: "ldxp", in_stock: "true" };
  const params = Promise.resolve({ slug: productSlug });
  const searchParams = Promise.resolve({ product: productSlug });
  const filtered = await productMetadata({ params, searchParams });
  assert.equal(filtered.title, "商品报价");
  assert.deepEqual(filtered.robots, { index: false, follow: false });
  assert.equal(new URL(filtered.alternates.canonical).pathname, "/products/claude-pro");
  const redirect = await filteredMetadata({ searchParams });
  assert.deepEqual(redirect.robots, { index: false, follow: true });
  assert.equal(redirect.alternates.canonical, filtered.alternates.canonical);
  const alias = await productMetadata({ params: Promise.resolve({ slug: "chatgpt-pro-5x" }), searchParams: Promise.resolve({}) });
  assert.equal(new URL(alias.alternates.canonical).pathname, "/products/chatgpt-pro-100");
  assert.notEqual(alias.robots?.index, false);
  const brand = await brandMetadata({ params: Promise.resolve({ slug: "claude" }), searchParams: Promise.resolve({}) });
  assert.ok(brand.alternates?.canonical);
  for (status of [503, 502, 504, 0]) {
    calls.length = 0;
    const nodes = catalogDescendants(await ProductCatalogPage({ productSlug, rawParams }));
    assert.ok(nodes.some((node) => node.type?.name === "CatalogRetryButton"));
    assert.ok(nodes.some((node) => node.props?.role === "alert"));
    assert.equal(calls.length, 1);
    assert.equal(calls[0].pathname, "/api/v1/products/claude-pro");
    for (const [key, value] of Object.entries(rawParams)) assert.equal(calls[0].searchParams.get(key), value);
  }
  status = 404;
  assert.equal((await productMetadata({ params, searchParams })).title, "产品不存在");
  await assert.rejects(ProductCatalogPage({ productSlug, rawParams }), /404/);
  status = 500;
  await assert.rejects(ProductCatalogPage({ productSlug, rawParams }), /API 500/);
});

test("only a timed-out catalog can recover without user input; empty filters stay empty", async (context) => {
  let failure = "TimeoutError";
  const reads = [];
  context.mock.method(globalThis, "fetch", async (url) => {
    if (String(url).includes("/meta")) return Response.json(mockCatalogMetadata());
    if (String(url).includes("/catalog/groups")) reads.push(new URL(url).searchParams);
    if (String(url).includes("/catalog/groups") && failure) {
      if (typeof failure === "number") return new Response(null, { status: failure });
      throw new DOMException("read failed", failure);
    }
    return Response.json({ items: [], total: 0, snapshot_id: 12 });
  });
  const rawParams = { source_platform: "16688", q: "Plus", comparable: "true" };
  const pending = catalogDescendants(await ProductCatalogPage({ rawParams }));
  assert.equal(reads.length, 1);
  assert.equal(pending.filter((node) => node.type?.name === "CatalogTimeoutRecovery").length, 1);
  for (failure of ["AbortError", 422, 429]) {
    reads.length = 0;
    const failed = catalogDescendants(await ProductCatalogPage({ rawParams }));
    assert.equal(reads.length, 1);
    assert.ok(failed.some((node) => node.props?.role === "alert"));
    assert.ok(!failed.some((node) => node.type?.name === "CatalogTimeoutRecovery"));
  }
  failure = null;
  reads.length = 0;
  const empty = catalogDescendants(await ProductCatalogPage({ rawParams }));
  assert.equal(reads.length, 1);
  for (const [key, value] of Object.entries(rawParams)) assert.equal(reads[0].get(key), value);
  assert.ok(empty.some((node) => node.props?.className === "catalog-empty"));
  assert.ok(!empty.some((node) => node.type?.name === "CatalogTimeoutRecovery" || node.props?.role === "alert"));
});

test("empty brand catalog keeps its brand when opening related offers", async (context) => {
  context.mock.method(globalThis, "fetch", async (url) => new Response(JSON.stringify(
    String(url).includes("/meta")
      ? mockCatalogMetadata()
      : { items: [], total: 0, snapshot_id: 42, offer_total: 0, in_stock_count: 0, comparable_offer_count: 0, trusted_offer_count: 0, last_updated_at: null, snapshot_at: null }
  ), { status: 200 }));

  const nodes = catalogDescendants(await ProductCatalogPage({ rawParams: { brand: "Claude" } }));
  const empty = nodes.find((node) => node.props?.className === "catalog-empty");
  assert.ok(empty, "an empty brand catalog must expose its related-offers action");
  const relatedLink = catalogLink(catalogDescendants(empty), (url) => url.pathname === "/brands/claude");
  assertCatalogScope(relatedLink, { comparable: "false" });
});

test("canonical brand pages keep search, source and stock filters on the brand path", async (context) => {
  const calls = [];
  context.mock.method(globalThis, "fetch", async (url) => {
    calls.push(String(url));
    return new Response(JSON.stringify(String(url).includes("/meta") ? mockCatalogMetadata() : { items: [], total: 0 }), { status: 200 });
  });
  const nodes = catalogDescendants(await ProductCatalogPage({ catalogBrand: "Claude", rawParams: { ...widenedCatalogScope, brand: "OpenAI" } }));
  const filters = nodes.find((node) => node.type?.name === "OfferScopeControls");
  assert.equal(filters.props.action, "/brands/claude");
  assert.equal(filters.props.hiddenFields.brand, undefined);
  assert.equal(new URL(calls.find((url) => url.includes("/catalog/groups"))).searchParams.get("brand"), "Claude");
  const sourceLink = catalogLink(nodes, (url) => url.pathname === "/brands/claude" && url.searchParams.get("source_platform") === "16688");
  const { brand, ...scope } = widenedCatalogScope;
  assertCatalogScope(sourceLink, { ...scope, source_platform: "16688" });
  const search = catalogDescendants(OfferScopeControls(filters.props)).find((node) => node.type?.name === "SearchBox");
  const cleared = new URL(buildSearchHref(search.props.action, "", search.props.filters), "https://example.test");
  assert.equal(cleared.pathname, "/brands/claude");
  assert.equal(cleared.searchParams.has("brand"), false);
  assert.equal(cleared.searchParams.has("q"), false);
  assert.equal(cleared.searchParams.get("in_stock"), "true");
});

test("quick filter pills, sort control, exclude field, and removable active filter chips work together", () => {
  const values = filterValues({
    in_stock: "true",
    warranty: "covered",
    period: "one_month",
    min_price: "20",
    max_price: "100",
    exclude: "拼车",
    sort: "price_desc",
  });
  const tree = OfferScopeControls({
    action: "/products",
    values,
    hiddenFields: { q: "真机cdk" },
    resetHref: "/products?q=%E7%9C%9F%E6%9C%BAcdk",
  });
  const nodes = catalogDescendants(tree);
  const quickPills = nodes.filter((node) => node.props?.className === "offer-quick-pill");
  assert.ok(quickPills.length >= 6);
  const inStockPill = quickPills.find((pill) => [pill.props.children].flat(Infinity).includes("仅看有货"));
  assert.equal(inStockPill?.props["data-active"], "true");

  const activeChips = nodes.filter((node) => node.props?.className === "offer-active-chip");
  assert.ok(activeChips.length >= 6, "all active filters should appear as removable chips");
  const priceChip = activeChips.find((chip) => chip.props["aria-label"] === "移除筛选：¥20–100");
  assert.ok(priceChip);
  const withoutPrice = new URL(priceChip.props.href, "https://example.test");
  assert.equal(withoutPrice.searchParams.has("min_price"), false);
  assert.equal(withoutPrice.searchParams.has("max_price"), false);
  assert.equal(withoutPrice.searchParams.get("q"), "真机cdk");
  assert.equal(withoutPrice.searchParams.get("warranty"), "covered");

  const sortControl = nodes.find((node) => node.type?.name === "OfferSortControl");
  assert.equal(sortControl?.props.value, "price_desc");
  assert.equal(sortControl?.props.hasSearch, true);

  const form = nodes.find((node) => node.type?.name === "FilterForm");
  const excludeInput = catalogDescendants(form.type(form.props)).find((node) => node.type === "input" && node.props.name === "exclude");
  assert.equal(excludeInput?.props.defaultValue, "拼车");
  assert.equal(offerQuery({ exclude: "拼车", sort: "heat" }).get("exclude"), "拼车");
  assert.equal(offerQuery({ exclude: "拼车", sort: "heat" }).get("sort"), "heat");
});

test("catalog search automatically widens to related offers when comparable search returns zero groups", async (context) => {
  const calls = [];
  context.mock.method(globalThis, "fetch", async (url) => {
    const str = String(url);
    calls.push(str);
    if (str.includes("/meta")) return Response.json(mockCatalogMetadata());
    if (str.includes("/ads")) return Response.json({ enabled: false, items: [] });
    if (str.includes("comparable=true")) {
      return Response.json({ items: [], total: 0, offer_total: 0, in_stock_count: 0, comparable_offer_count: 0, trusted_offer_count: 0, last_updated_at: null, snapshot_id: 42, snapshot_at: null });
    }
    return Response.json({
      items: [{
        product_slug: "gemini-pro",
        product_name: "Gemini Pro",
        fingerprint: "fp-1",
        offer_count: 1,
        shop_count: 1,
        in_stock_count: 1,
        price_currency: "CNY",
        lowest_price: "19.20",
        highest_price: "19.20",
        latest_observed_at: "2026-12-08T00:00:00Z",
        representative: { id: 1, shop_token: "s1", shop_name: "Shop", source_platform: "ldxp", source_platform_label: "链动小铺", source_kind: "card", source_kind_label: "卡网", original_name: "Gemini Pro 体验版", original_category: "", original_description: "", description_available: true, match_snippet: "真机渠道兑换说明", match_terms: ["真机"], goods_type: "", price: "19.20", market_price: null, currency: "CNY", stock_count: 10, stock_status: "in_stock", auto_delivery: true, tags: [], risk_flags: [], delivery_type: "trial_account", is_comparable: false, service_period: "three_months", warranty: "none", use_scenarios: [], item_fingerprint: "fp-1", low_price_warning: null, is_trusted_price: false, source_health: { score: 80, label: "稳定", reasons: [] }, source_url: "https://example.com", first_seen_at: "2026-12-08T00:00:00Z", last_seen_at: "2026-12-08T00:00:00Z", observed_at: "2026-12-08T00:00:00Z" },
      }],
      total: 1,
      offer_total: 1,
      in_stock_count: 1,
      comparable_offer_count: 0,
      trusted_offer_count: 0,
      last_updated_at: "2026-12-08T00:00:00Z",
      snapshot_id: 42,
      snapshot_at: "2026-12-08T00:00:00Z",
    });
  });

  const nodes = catalogDescendants(await ProductCatalogPage({ rawParams: { q: "真机cdk" } }));
  const groupCalls = calls.filter((url) => url.includes("/catalog/groups"));
  assert.equal(groupCalls.length, 2, "must fall back once without comparable=true");
  assert.ok(groupCalls[0].includes("comparable=true"));
  assert.equal(groupCalls[1].includes("comparable="), false);
  const table = nodes.find((node) => node.type?.name === "OfferGroupTable");
  assert.equal(table?.props.totalCount, 1);
  const statusBanner = nodes.find((node) => node.props?.role === "status" && [node.props.children].flat(Infinity).some((c) => typeof c === "string" && c.includes("已自动包含相关商品")));
  assert.ok(statusBanner);

  // Turning off "含相关商品" (via quick pill or active chip) after auto-widen
  // must emit explicit comparable=true so the page does not immediately re-widen.
  const relatedPill = nodes.find((node) => node.props?.className === "offer-quick-pill" && [node.props.children].flat(Infinity).includes("含相关商品"));
  assert.ok(relatedPill);
  assert.equal(relatedPill.props["aria-pressed"], undefined, "anchor links must not emit aria-pressed");
  assert.equal(new URL(relatedPill.props.href, "https://example.test").searchParams.get("comparable"), "true");

  const relatedChip = nodes.find((node) => node.props?.className === "offer-active-chip" && node.props["aria-label"] === "移除筛选：含相关商品");
  assert.ok(relatedChip);
  assert.equal(new URL(relatedChip.props.href, "https://example.test").searchParams.get("comparable"), "true");

  // Once the user explicitly locks comparable=true, subsequent quick pills and
  // sort controls must retain comparable=true rather than dropping back to auto-widen.
  const lockedNodes = catalogDescendants(OfferScopeControls({
    action: "/products",
    values: filterValues({ comparable: "true" }),
    hiddenFields: { q: "真机cdk" },
    resetHref: "/products?q=%E7%9C%9F%E6%9C%BAcdk",
    explicitComparable: true,
  }));
  const inStockLocked = lockedNodes.find((node) => node.props?.className === "offer-quick-pill" && [node.props.children].flat(Infinity).includes("仅看有货"));
  assert.equal(new URL(inStockLocked.props.href, "https://example.test").searchParams.get("comparable"), "true");
  const sortLocked = lockedNodes.find((node) => node.type?.name === "OfferSortControl");
  assert.equal(sortLocked?.props.currentFilters.comparable, "true");
  const searchLocked = lockedNodes.find((node) => node.type?.name === "SearchBox");
  assert.equal(new URL(buildSearchHref(searchLocked.props.action, "反重力", searchLocked.props.filters), "https://example.test").searchParams.get("comparable"), "true");

  // Conversely, submitting a search or clicking a delivery switch from the default
  // page (implicit comparable, explicitComparable=false) must NOT inject comparable=true
  // so zero-result search auto-widening remains active.
  const defaultNodes = catalogDescendants(OfferScopeControls({
    action: "/products",
    values: filterValues({}),
    hiddenFields: {},
    resetHref: "/products",
  }));
  const defaultSearch = defaultNodes.find((node) => node.type?.name === "SearchBox");
  const defaultSearchUrl = new URL(buildSearchHref(defaultSearch.props.action, "反重力", defaultSearch.props.filters), "https://example.test");
  assert.equal(defaultSearchUrl.searchParams.has("comparable"), false);
  assert.equal(defaultSearchUrl.searchParams.get("q"), "反重力");
  const defaultDeliveryLinks = catalogDescendants(defaultNodes.find((node) => node.props?.className === "offer-delivery-switch"))
    .filter((node) => typeof node.props?.href === "string");
  assert.equal(new URL(defaultDeliveryLinks[1].props.href, "https://example.test").searchParams.has("comparable"), false);
});
