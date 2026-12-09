import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { activeMobileTab, getMobileTabs } from "../lib/mobile-tabbar.ts";
import { MobileTabBarContent } from "../components/mobile-tab-bar.tsx";

test("getMobileTabs exposes 4 App tabs when relay hub is enabled and degrades cleanly to 3", () => {
  const full = getMobileTabs(true);
  assert.deepEqual(
    full.map((tab) => [tab.id, tab.label, tab.href]),
    [
      ["quotes", "报价", "/products"],
      ["relays", "中转站", "/relays"],
      ["lab", "实验室", "/skills"],
      ["account", "我的", "/account"],
    ]
  );

  const withoutRelay = getMobileTabs(false);
  assert.deepEqual(
    withoutRelay.map((tab) => tab.id),
    ["quotes", "lab", "account"]
  );
});

test("activeMobileTab maps routes accurately and leaves standalone utility pages unselected", () => {
  assert.equal(activeMobileTab("/products"), "quotes");
  assert.equal(activeMobileTab("/products/chatgpt-pro-100"), "quotes");
  assert.equal(activeMobileTab("/brands/openai"), "quotes");
  assert.equal(activeMobileTab("/offers/12345"), "quotes");
  assert.equal(activeMobileTab("/shops"), "quotes");
  assert.equal(activeMobileTab("/shops/demo-shop"), "quotes");

  assert.equal(activeMobileTab("/relays"), "relays");
  assert.equal(activeMobileTab("/relays/11"), "relays");
  assert.equal(activeMobileTab("/products", "brand=%E4%B8%AD%E8%BD%AC%E7%AB%99", true), "relays");
  assert.equal(activeMobileTab("/products", "platform=%E4%B8%AD%E8%BD%AC%E7%AB%99", true), "relays");
  assert.equal(activeMobileTab("/products", "brand=%E4%B8%AD%E8%BD%AC%E7%AB%99", false), "quotes");
  assert.equal(activeMobileTab("/relays", "", false), null);

  assert.equal(activeMobileTab("/skills"), "lab");
  assert.equal(activeMobileTab("/skills/agent-browser"), "lab");

  assert.equal(activeMobileTab("/account"), "account");
  assert.equal(activeMobileTab("/watchlist"), "account");

  // Standalone landing and utility routes must not highlight an unrelated tab.
  assert.equal(activeMobileTab("/"), null);
  assert.equal(activeMobileTab("/shops/submit"), null);
  assert.equal(activeMobileTab("/alerts"), null);
  assert.equal(activeMobileTab("/tools/cost-calculator"), null);
  assert.equal(activeMobileTab("/reports"), null);
  assert.equal(activeMobileTab("/methodology"), null);
});

test("MobileTabBarContent renders exact labels, active aria-current and auth dot", () => {
  const guestHtml = renderToStaticMarkup(
    createElement(MobileTabBarContent, {
      relayHubEnabled: true,
      authenticated: false,
      pathnameOverride: "/products/chatgpt-pro-100",
    })
  );
  for (const label of ["报价", "中转站", "实验室", "我的"]) {
    assert.match(guestHtml, new RegExp(label));
  }
  assert.equal((guestHtml.match(/aria-current="page"/g) || []).length, 1);
  assert.match(guestHtml, /<a[^>]*aria-current="page"[^>]*href="\/products"/);
  assert.doesNotMatch(guestHtml, /mobile-tab-auth-dot/);

  const authedHtml = renderToStaticMarkup(
    createElement(MobileTabBarContent, {
      relayHubEnabled: false,
      authenticated: true,
      pathnameOverride: "/watchlist",
    })
  );
  assert.doesNotMatch(authedHtml, /中转站/);
  assert.match(authedHtml, /<a[^>]*aria-current="page"[^>]*href="\/account"/);
  assert.match(authedHtml, /mobile-tab-auth-dot/);
});
