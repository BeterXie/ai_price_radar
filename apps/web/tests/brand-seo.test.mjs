import assert from "node:assert/strict";
import test from "node:test";
import { generateMetadata } from "../app/brands/[slug]/page.tsx";
import ProductsPage from "../app/products/page.tsx";
import robots from "../app/robots.ts";
import { OfferScopeControls } from "../components/offer-scope-controls.tsx";

test("only a populated, unfiltered brand URL is indexable and variants keep its canonical", async (context) => {
  let offerCount = 3;
  context.mock.method(globalThis, "fetch", async () => new Response(JSON.stringify({ items: [], offer_count: offerCount }), { status: 200 }));
  const props = { params: Promise.resolve({ slug: "claude" }), searchParams: Promise.resolve({}) };
  const canonical = "https://ai.pricememo.cn/brands/claude";
  const clean = await generateMetadata(props);
  assert.equal(clean.robots.index, true);
  assert.equal(clean.alternates.canonical, canonical);
  assert.match(clean.title, /Claude 比价/);
  for (const filters of [{ q: "Max" }, { in_stock: "true" }, { brand: "OpenAI" }, { source_platform: "16688" }]) {
    const filtered = await generateMetadata({ ...props, searchParams: Promise.resolve(filters) });
    assert.equal(filtered.robots.index, false);
    assert.equal(filtered.robots.follow, false);
    assert.equal(filtered.alternates.canonical, canonical);
  }
  offerCount = 0;
  assert.equal((await generateMetadata(props)).robots.index, false);
  const missing = await generateMetadata({ ...props, params: Promise.resolve({ slug: "unknown" }) });
  assert.equal(missing.robots.index, false);
});

test("legacy brand and platform links permanently redirect while retaining search filters", async () => {
  const page = ProductsPage.default || ProductsPage;
  for (const name of ["brand", "platform"]) {
    await assert.rejects(() => page({ searchParams: Promise.resolve({ [name]: "Claude", q: "Max", in_stock: "true", comparable: "false" }) }), (error) => {
      assert.match(error.digest, /NEXT_REDIRECT/);
      assert.match(error.digest, /\/brands\/claude\?q=Max&in_stock=true&comparable=false;308;/);
      return true;
    });
  }
});

test("robots.txt disallows parameterized filter combinations and quick filter pills carry rel=nofollow", () => {
  const robotsFn = robots.default || robots;
  const config = robotsFn();
  const disallow = Array.isArray(config.rules) ? config.rules.flatMap((r) => r.disallow || []) : config.rules.disallow || [];
  for (const rule of ["/*?*in_stock=", "/*?*delivery_type=", "/*?*warranty=", "/*?*period=", "/*?*comparable=", "/*?*source_platform=", "/*?*q="]) {
    assert.ok(disallow.includes(rule), `expected robots disallow rule ${rule}`);
  }
  const tree = OfferScopeControls({
    action: "/products",
    values: { in_stock: "true", comparable: "true" },
    resetHref: "/products",
    showDeliveryShortcuts: true,
  });
  const links = [];
  const walk = (node) => {
    if (!node || typeof node !== "object") return;
    if (Array.isArray(node)) { node.forEach(walk); return; }
    if (node.props?.href) links.push(node.props);
    if (node.props?.children) walk(node.props.children);
  };
  walk(tree);
  const quickPills = links.filter((p) => p.className === "offer-quick-pill");
  const activeChips = links.filter((p) => p.className === "offer-active-chip");
  assert.ok(quickPills.length >= 4);
  assert.ok(activeChips.length >= 1);
  assert.ok(quickPills.every((p) => p.rel === "nofollow"));
  assert.ok(activeChips.every((p) => p.rel === "nofollow"));
});
