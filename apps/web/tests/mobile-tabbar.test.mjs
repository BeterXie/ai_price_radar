import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { activeMobileTab, getMobileTabs, MOBILE_MORE_LINKS } from "../lib/mobile-tabbar.ts";
import { toolDirectoryHref, toolScopeFromFilter } from "../lib/ai-tools.ts";
import { MobileTabBarContent } from "../components/mobile-tab-bar.tsx";
import { formatAccountMigrationNotice, nextAccountMigrationNotice } from "../components/account-client.tsx";

const WEB_ROOT = path.resolve(import.meta.dirname, "..");

test("getMobileTabs keeps AI services in the center and groups secondary destinations under More", () => {
  const full = getMobileTabs(true);
  assert.deepEqual(
    full.map((tab) => [tab.id, tab.label, tab.href]),
    [
      ["quotes", "报价", "/products"],
      ["relays", "AI 服务", "/relays"],
      ["more", "更多", undefined],
    ]
  );

  const withoutRelay = getMobileTabs(false);
  assert.deepEqual(
    withoutRelay.map((tab) => tab.id),
    ["quotes", "more"]
  );
  assert.deepEqual(MOBILE_MORE_LINKS.map(({ id, label, href }) => [id, label, href]), [
    ["tools", "AI 工具", "/tools"],
    ["news", "AI 资讯", "/skills"],
    ["account", "我的", "/account"],
  ]);
});

test("AI tool category filters round-trip through the directory URL", () => {
  const quote = new URL(toolDirectoryHref("可查报价", " ChatGPT "), "https://ai.pricememo.cn");
  assert.deepEqual(Object.fromEntries(quote.searchParams), { filter: "可查报价", q: "ChatGPT" });
  assert.equal(toolScopeFromFilter(quote.searchParams.get("filter")), "可查报价");
  assert.equal(toolScopeFromFilter("未知分类"), "全部");
  assert.equal(new URL(toolDirectoryHref("全部"), "https://ai.pricememo.cn").pathname, "/tools");
});

test("Skills is one AI tool category and keeps tags, models, card view and query in place", () => {
  const href = toolDirectoryHref("Skills 技能库", " browser ", "category=skills&tag=agent&model=Claude&page=7&view=card");
  assert.equal(href, "/tools?category=skills&tag=agent&model=Claude&view=card&q=browser");
  assert.equal(toolDirectoryHref("Skills 技能库", "", "category=skills&q=browser"), "/tools?category=skills");
});

test("activeMobileTab maps routes accurately including tools hub and standalone routes", () => {
  assert.equal(activeMobileTab("/products"), "quotes");
  assert.equal(activeMobileTab("/products/chatgpt-pro-100"), "quotes");
  assert.equal(activeMobileTab("/brands/openai"), "quotes");
  assert.equal(activeMobileTab("/offers/12345"), "quotes");
  assert.equal(activeMobileTab("/shops"), "quotes");
  assert.equal(activeMobileTab("/shops/demo-shop"), "quotes");
  assert.equal(activeMobileTab("/sources/kmdian"), "quotes");
  assert.equal(activeMobileTab("/sources/kmdian/products/chatgpt-plus"), "quotes");

  assert.equal(activeMobileTab("/relays"), "relays");
  assert.equal(activeMobileTab("/relays/11"), "relays");
  assert.equal(activeMobileTab("/products", "brand=%E4%B8%AD%E8%BD%AC%E7%AB%99", true), "relays");
  assert.equal(activeMobileTab("/products", "platform=%E4%B8%AD%E8%BD%AC%E7%AB%99", true), "relays");
  assert.equal(activeMobileTab("/products", "brand=%E4%B8%AD%E8%BD%AC%E7%AB%99", false), null);
  assert.equal(activeMobileTab("/relays", "", false), null);

  assert.equal(activeMobileTab("/skills"), "news");
  assert.equal(activeMobileTab("/skills", "kind=skill"), "tools");
  assert.equal(activeMobileTab("/skills", "kind=pk"), "news");
  assert.equal(activeMobileTab("/skills/pelican-bicycle-benchmark"), "news");
  assert.equal(activeMobileTab("/tools/skills"), "tools");
  assert.equal(activeMobileTab("/tools", "category=skills"), "tools");
  assert.equal(activeMobileTab("/tools/chatgpt"), "tools");

  assert.equal(activeMobileTab("/tools"), "tools");
  assert.equal(activeMobileTab("/tools/2fa"), "tools");
  assert.equal(activeMobileTab("/tools/cost-calculator"), "tools");
  assert.equal(activeMobileTab("/compare"), "tools");
  assert.equal(activeMobileTab("/alerts"), "tools");
  assert.equal(activeMobileTab("/reports"), "tools");
  assert.equal(activeMobileTab("/reports/2026-W10"), "tools");
  assert.equal(activeMobileTab("/guides"), "tools");
  assert.equal(activeMobileTab("/guides/buying-checklist"), "tools");
  assert.equal(activeMobileTab("/methodology"), "tools");
  assert.equal(activeMobileTab("/articles"), "news");
  assert.equal(activeMobileTab("/advertise"), "tools");

  assert.equal(activeMobileTab("/account"), "account");
  assert.equal(activeMobileTab("/watchlist"), "account");

  // Standalone entry routes must not highlight an unrelated tab.
  assert.equal(activeMobileTab("/"), null);
  assert.equal(activeMobileTab("/shops/submit"), null);
});

test("the quote directory uses a price-tag mark in both desktop and mobile navigation", () => {
  const directory = readFileSync(path.join(WEB_ROOT, "components", "directory-header.tsx"), "utf8");
  const mobile = readFileSync(path.join(WEB_ROOT, "components", "mobile-tab-bar.tsx"), "utf8");
  assert.match(directory, /import \{[^}]*\bTag\b[^}]*\} from "@phosphor-icons\/react"/s);
  assert.match(directory, /href: PRODUCTS_PATH, label: "报价目录", icon: Tag/);
  assert.match(mobile, /quotes: Tag/);
});

test("MobileTabBarContent renders exact labels, active aria-current and auth dot", () => {
  const guestHtml = renderToStaticMarkup(
    createElement(MobileTabBarContent, {
      relayHubEnabled: true,
      authenticated: false,
      pathnameOverride: "/products/chatgpt-pro-100",
    })
  );
  for (const label of ["首页", "AI 服务", "更多", "AI 工具", "AI 资讯", "我的"]) {
    assert.match(guestHtml, new RegExp(label));
  }
  assert.doesNotMatch(guestHtml, /aria-current="page"|href="\/products"/);
  assert.match(guestHtml, /<a[^>]*href="\/"/);
  assert.doesNotMatch(guestHtml, /mobile-tab-auth-dot/);
  const primaryNav = guestHtml.match(/<nav\b[^>]*aria-label="底部主导航".*?<\/nav>/s)[0];
  assert.equal((primaryNav.match(/<a\b/g) || []).length, 2);
  assert.match(primaryNav, /<button[^>]*aria-haspopup="dialog"[^>]*aria-expanded="false"/);
  assert.doesNotMatch(primaryNav, /href="\/(tools|skills|account)"/);
  assert.match(guestHtml, /<dialog[^>]*aria-labelledby=/);
  assert.doesNotMatch(guestHtml, /<dialog[^>]*\sopen(?:\s|=|>)/);

  const toolsHtml = renderToStaticMarkup(
    createElement(MobileTabBarContent, {
      relayHubEnabled: true,
      authenticated: false,
      pathnameOverride: "/tools/2fa",
    })
  );
  assert.equal((toolsHtml.match(/aria-current="page"/g) || []).length, 1);
  assert.match(toolsHtml, /<a[^>]*aria-current="page"[^>]*href="\/tools"/);
  assert.match(toolsHtml, /<button[^>]*aria-haspopup="dialog"[^>]*data-active="true"/);

  const authedHtml = renderToStaticMarkup(
    createElement(MobileTabBarContent, {
      relayHubEnabled: false,
      authenticated: true,
      pathnameOverride: "/watchlist",
    })
  );
  assert.doesNotMatch(authedHtml, /href="\/relays"/);
  assert.match(authedHtml, /<a[^>]*aria-current="page"[^>]*href="\/account"/);
  assert.match(authedHtml, /mobile-tab-auth-dot/);
});

test("the floating shortcut always points to the other destination without claiming it is active", () => {
  const render = (pathnameOverride, queryString = "", relayHubEnabled = true) => {
    const html = renderToStaticMarkup(createElement(MobileTabBarContent, { pathnameOverride, queryString, relayHubEnabled }));
    const first = html.match(/<a\b[^>]*>.*?<\/a>/s)[0];
    assert.doesNotMatch(first, /aria-current/);
    const primaryNav = html.match(/<nav\b[^>]*aria-label="底部主导航".*?<\/nav>/s)[0];
    assert.equal((primaryNav.match(/<a\b/g) || []).length, relayHubEnabled ? 2 : 1);
    return first;
  };
  for (const path of ["/products", "/products/chatgpt-plus", "/brands/openai", "/shops/demo", "/offers/1", "/sources/kmdian/products/chatgpt-plus"]) {
    assert.match(render(path, "q=Plus&source_platform=kmdian"), /href="\/".*首页/);
    assert.match(render(path, "", false), /href="\/".*首页/);
  }
  for (const path of ["/", "/tools", "/relays", "/skills", "/account", "/watchlist", "/shops/submit", "/articles", "/corrections"]) {
    assert.match(render(path), /href="\/products".*报价/);
  }
  assert.match(render("/products", "brand=中转站"), /href="\/products".*报价/);
  assert.match(render("/products", "brand=中转站", false), /href="\/products".*报价/);
  assert.match(render("/products", "brand=邮箱&brand=中转站"), /href="\/products".*报价/);
  assert.match(render("/products", "brand=中转站&platform=邮箱"), /href="\/products".*报价/);
  assert.match(render("/products", "platform=中转站&brand=邮箱"), /href="\/".*首页/);
  assert.match(render("/products", "platform=中转站&platform=邮箱"), /href="\/".*首页/);
  assert.notEqual(render("/").match(/<svg.*?<\/svg>/s)[0], render("/products").match(/<svg.*?<\/svg>/s)[0]);
});

test("formatAccountMigrationNotice reports success, partial failure, full failure and GET errors explicitly", () => {
  assert.equal(formatAccountMigrationNotice({ attempted: 0, succeeded: 0, failed: 0 }), null);

  const errNotice = formatAccountMigrationNotice({ attempted: 0, succeeded: 0, failed: 0, error: true });
  assert.equal(errNotice?.type, "warning");
  assert.match(errNotice?.text || "", /暂时无法自动同步/);

  const partial = formatAccountMigrationNotice({ attempted: 3, succeeded: 2, failed: 1 });
  assert.equal(partial?.type, "warning");
  assert.match(partial?.text || "", /已同步 2 项.*另有 1 项未同步/);

  const allFailed = formatAccountMigrationNotice({ attempted: 2, succeeded: 0, failed: 2 });
  assert.equal(allFailed?.type, "warning");
  assert.match(allFailed?.text || "", /2 项关注同步失败/);

  const ok = formatAccountMigrationNotice({ attempted: 2, succeeded: 2, failed: 0 });
  assert.equal(ok?.type, "success");
  assert.match(ok?.text || "", /2 项关注同步至云端/);

  // Zero-pending result clears stale warnings (e.g. after syncing in another tab) but keeps prior success banners.
  assert.equal(nextAccountMigrationNotice(allFailed, { attempted: 0, succeeded: 0, failed: 0 }), null);
  assert.equal(nextAccountMigrationNotice(errNotice, { attempted: 0, succeeded: 0, failed: 0 }), null);
  assert.deepEqual(nextAccountMigrationNotice(ok, { attempted: 0, succeeded: 0, failed: 0 }), ok);
});

test("landscape short viewports keep navigation/account accessible and floating prompts clear BackToTop", () => {
  const globalsCss = readFileSync(path.join(WEB_ROOT, "app", "globals.css"), "utf8");
  const directoryCss = readFileSync(path.join(WEB_ROOT, "app", "directory.css"), "utf8");
  const relayCatalogTsx = readFileSync(path.join(WEB_ROOT, "components", "relay-catalog-page.tsx"), "utf8");
  const communityPrompts = readFileSync(path.join(WEB_ROOT, "components", "community-prompts.tsx"), "utf8");
  const layoutTsx = readFileSync(path.join(WEB_ROOT, "app", "layout.tsx"), "utf8");

  // Both headers must scope tab-bar deduplication and portrait hamburger hiding to (max-width: 960px) and (min-height: 461px).
  assert.match(globalsCss, /@media \(max-width: 960px\) and \(min-height: 461px\)[\s\S]*?html\[data-brand="pricememo"\] \.header-mobile-menu\s*\{\s*display:\s*none;\s*\}[\s\S]*?\.mobile-nav-tab-dup\s*\{\s*display:\s*none;\s*\}[\s\S]*?\.mobile-tab-bar\s*\{/);
  assert.match(directoryCss, /@media \(max-width: 960px\) and \(min-height: 461px\)[\s\S]*?\.directory-account\s*\{\s*display:\s*none;\s*\}[\s\S]*?\.directory-mobile-menu\s*\{\s*display:\s*none;\s*\}/);

  // Mobile quote cards visually hide desktop full labels (preserving screen-reader text) and hide unknown periods on <= 700px.
  assert.match(directoryCss, /^\.quote-label-short\s*\{\s*display:\s*none;\s*\}/m);
  assert.match(directoryCss, /@media \(max-width: 700px\)[\s\S]*?\.brand-quotes-pricememo \.quote-market-table \.quote-label-full\s*\{[\s\S]*?clip-path:\s*inset\(50%\);[\s\S]*?\}[\s\S]*?\.brand-quotes-pricememo \.quote-period-unknown\s*\{\s*display:\s*none;\s*\}/);

  // The relay directory starts with sponsors on all screens. Brand filters live in the quotes catalogue.
  assert.doesNotMatch(relayCatalogTsx, /relay-brand-switcher|CatalogScrollNav|品牌与商品筛选/);
  assert.match(relayCatalogTsx, /<RelaySponsorBoard/);

  // CommunityPrompts must use the high floating offset so it does not cover BackToTop on mobile.
  assert.match(communityPrompts, /floating-above-tabbar-high/);
  // Default viewport fit stays intact so landscape notched devices are not clipped horizontally.
  assert.doesNotMatch(layoutTsx, /viewportFit:\s*"cover"/);
});
