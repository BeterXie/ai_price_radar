import assert from "node:assert/strict";
import test from "node:test";

import SourcePage from "../app/sources/[source]/page.tsx";
import SourcesPage from "../app/sources/page.tsx";
import ShopsPage from "../app/shops/page.tsx";
import ShopPage from "../app/shops/[token]/page.tsx";
import { PaginationNav } from "../components/pagination-nav.tsx";
import { generateMetadata as brandMetadata } from "../app/brands/[slug]/page.tsx";

function links(node) {
  if (!node || typeof node !== "object") return [];
  return [
    ...(node.props?.href ? [node.props] : []),
    ...[node.props?.children].flat(Infinity).flatMap(links),
  ];
}

test("shop pagination keeps both links without preloading adjacent price histories", () => {
  const nav = PaginationNav({ page: 2, totalPages: 4, hrefForPage: (n) => "/shops/demo?page=" + n });
  assert.deepEqual(links(nav).map(({ href, prefetch }) => [href, prefetch]), [
    ["/shops/demo?page=1", false], ["/shops/demo?page=3", false],
  ]);
});

test("source and shop lists keep crawlable URLs without preloading every quote page", async (context) => {
  const product = { slug: "chatgpt-plus", display_name: "ChatGPT Plus", offer_count: 10 };
  const shop = {
    token: "test-shop", name: "Test shop", source_platform_label: "16688",
    first_seen_at: "2026-12-01T01:01:01Z", last_seen_at: "2026-12-15T01:01:01Z",
    offer_count: 10, in_stock_count: 5, product_slugs: [product.slug],
    products: [product], offers: [], source_health: { reasons: [] },
  };
  context.mock.method(globalThis, "fetch", async (url) => {
    const result = {
      "/api/v1/meta": { source_platforms: [{ id: "16688", label: "16688" }] },
      "/api/v1/products": { items: [product], total: 1, offer_count: 10, in_stock_count: 5 },
      "/api/v1/shops/cards": { items: [shop], total: 1 },
      "/api/v1/shops/test-shop": shop,
    }[new URL(String(url)).pathname];
    assert.ok(result);
    return Response.json(result);
  });
  const props = { searchParams: Promise.resolve({}) };
  for (const [page, params, paths] of [
    [SourcesPage, {}, ["/sources/16688"]],
    [SourcePage, { source: "16688" }, ["/sources/16688/products/chatgpt-plus", "/shops/test-shop"]],
    [ShopsPage, {}, ["/shops/test-shop", "/shops?source_platform=16688"]],
    [ShopPage, { token: shop.token }, ["/products/chatgpt-plus"]],
  ]) {
    const tree = await (page.default || page)({ ...props, params: Promise.resolve(params) });
    const items = links(tree);
    for (const url of paths) assert.equal(items.find((item) => item.href === url)?.prefetch, false, url);
  }
});

test("brand metadata checks only the first product and skips filtered pages", async (context) => {
  let reads = 0;
  context.mock.method(globalThis, "fetch", async (url) => {
    const { searchParams } = new URL(String(url));
    assert.equal(searchParams.get("brand"), "OpenAI");
    assert.equal(searchParams.get("limit"), "1");
    return Response.json({ items: [], offer_count: reads++ === 0 ? 5 : 0 });
  });
  const metadata = (filters) => brandMetadata({ params: Promise.resolve({ slug: "openai" }), searchParams: Promise.resolve(filters) });
  assert.deepEqual((await metadata({ source_platform: "16688" })).robots, { index: false, follow: false });
  assert.equal(reads, 0);
  assert.deepEqual((await metadata({})).robots, { index: true, follow: true });
  assert.deepEqual((await metadata({})).robots, { index: false, follow: true });
});
