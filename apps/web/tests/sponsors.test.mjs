import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
process.env.NEXT_PUBLIC_SITE_ID = "pricememo";
const { AdSlot } = await import("../components/ad-slot.tsx");
const { SponsorCard } = await import("../components/sponsor-card.tsx");
const { SponsorShowcase } = await import("../components/sponsor-showcase.tsx");
const { SponsorGroup } = await import("../components/sponsor-group.tsx");
const { getContextualAds } = await import("../lib/contextual-ads.ts");

const slot = (id, placement = "home_hero") => ({ id, placement, title: "Claude API / Claude Code", description: "Line details", sponsor_name: `Sponsor ${id}`, link_url: `https://example.com/?placement=${placement}`, image_url: "/sponsors/sidrune.svg", badge: "", cta_text: "了解 API" });

test("OpenAI and Gemini sponsor groups retain configured order and DStar attribution", async (context) => {
  const url = "https://dstar.fyi/register?aff=NKQHLV9MYKL6&promo=A31FCBBA29A59C26";
  context.mock.method(globalThis, "fetch", async (request) => {
    const placement = new URL(request).searchParams.get("placement");
    return Response.json({ enabled: true, items: [
      { ...slot(1, placement), sponsor_name: "LLMPort" },
      { ...slot(2, placement), sponsor_name: "DStar", title: "GPT 与 Gemini，按组接入", link_url: url },
    ] });
  });
  for (const brand of ["OpenAI", "Gemini"]) {
    const ads = await getContextualAds(brand, "product_offers");
    assert.deepEqual(ads.detail.map((item) => item.sponsor_name), ["LLMPort", "DStar"]);
    const html = renderToStaticMarkup(createElement(SponsorGroup, { items: ads.detail }));
    assert.deepEqual([...html.matchAll(/data-ad-id="(\d+)"/g)].map((m) => +m[1]), [1, 2]);
    assert.match(html, /data-count="2"/);
    assert.match(html, /aff=NKQHLV9MYKL6&amp;promo=A31FCBBA29A59C26/);
    assert.equal((html.match(/sponsor-disclosure/g) || []).length, 2);
  }
});

test("intake sponsor keeps referral attribution, terms and its independent placement", async (context) => {
  const item = { ...slot(20, "shop_submit"), sponsor_name: "卡密小店", title: "专业数字卡密自动交易平台", description: "新商 7 天 1% 费率。注册后联系客服领取。", link_url: "https://m.kmdian.com/register?ref=PRICEMEMORY" };
  context.mock.method(globalThis, "fetch", async (url) => {
    assert.equal(new URL(url).searchParams.get("placement"), "shop_submit");
    return Response.json({ enabled: true, items: [item] });
  });
  const html = renderToStaticMarkup(await AdSlot({ placement: "shop_submit", variant: "intake", limit: 1 }));
  assert.match(html, /data-placement="shop_submit"/);
  assert.match(html, /ref=PRICEMEMORY/);
  assert.match(html, /联系客服领取/);
  assert.match(html, /nofollow sponsored/);
  context.mock.method(globalThis, "fetch", async () => Response.json({ enabled: false, items: [] }));
  assert.equal(await AdSlot({ placement: "shop_submit", variant: "intake", limit: 1 }), null);
});

test("a multiline shop campaign retains the whole first offer, conditions and long action", () => {
  const item = {
    ...slot(13, "shop_submit"),
    sponsor_name: "卡密小店",
    title: "专业数字卡密自动交易服务",
    description: "专属费率说明\r\n从专属链接注册\r\n按条件同步收录。",
    image_url: "/sponsors/kmdian.svg",
    link_url: "https://m.kmdian.com/register?ref=PRICEMEMORY",
    cta_text: "立即注册 · 免费获得流量曝光",
  };
  const render = props => renderToStaticMarkup(createElement(SponsorCard, { item: props, variant: "intake" }));
  const html = render(item);
  assert.match(html, /data-sponsor="卡密小店"/);
  assert.match(html, /class="sponsor-offer">专属费率说明<\/strong>从专属链接注册\n按条件同步收录。/);
  assert.match(html, /aria-label="立即注册 · 免费获得流量曝光 · 卡密小店"/);
  assert.match(html, /href="https:\/\/m.kmdian.com\/register\?ref=PRICEMEMORY"/);
  const detail = renderToStaticMarkup(createElement(SponsorGroup, { items: [item], className: "quote-detail-sponsor" }));
  assert.match(detail, /class="sponsor-cta-short">立即注册<\/span>/);
  assert.match(detail, /aria-label="立即注册 · 免费获得流量曝光 · 卡密小店"/);
  assert.match(detail, /按条件同步收录。/);
  assert.match(detail, /ref=PRICEMEMORY/);
  assert.doesNotMatch(render({ ...item, link_url: "" }), /sponsor-cta/);
});

test("sponsor showcase preserves configured order and hides empty placements", async (context) => {
  context.mock.method(globalThis, "fetch", async () => Response.json({ enabled: true, items: [slot(9), slot(2), slot(6)] }));
  const html = renderToStaticMarkup(await SponsorShowcase());
  assert.deepEqual([...html.matchAll(/data-ad-id="(\d+)"/g)].map((match) => Number(match[1])), [9, 2, 6]);
  assert.equal((html.match(/sponsor-primary/g) || []).length, 1);
  assert.doesNotMatch(html, /可用率|目录前三|糖果/);
  context.mock.method(globalThis, "fetch", async () => Response.json({ enabled: false, items: [] }));
  assert.equal(await SponsorShowcase(), null);
});

test("Sidrune homepage and relay campaigns keep their configured links", async (context) => {
  const sidrune = { ...slot(2, "home_hero"), sponsor_name: "Sidrune AI" };
  const relay = { ...slot(3, "relay_hub"), sponsor_name: "Sidrune AI" };
  context.mock.method(globalThis, "fetch", async (url) => {
    const placement = new URL(url).searchParams.get("placement");
    return Response.json({ enabled: true, items: placement === "home_hero" ? [sidrune] : [relay] });
  });
  const home = renderToStaticMarkup(await SponsorShowcase());
  assert.match(home, /data-ad-id="2"/);
  assert.match(home, /placement=home_hero/);
  const relayHtml = renderToStaticMarkup(await AdSlot({ placement: "relay_hub", limit: 2, variant: "sponsor" }));
  assert.match(relayHtml, /data-ad-id="3"/);
  assert.match(relayHtml, /placement=relay_hub/);
});

test("contextual slots separate Claude, OpenAI and Gemini and preserve placement URLs", async (context) => {
  const calls = [];
  const referral = "https://llmp.org/register?aff=8YFXND89MCPY&promo=PRICEMEMO";
  context.mock.method(globalThis, "fetch", async (url) => {
    const placement = new URL(url).searchParams.get("placement");
    calls.push(placement);
    const item = slot(placement.endsWith("_feed") ? 4 : 5, placement);
    if (placement.startsWith("openai_") || placement.startsWith("gemini_")) item.link_url = referral;
    return Response.json({ enabled: true, items: [item] });
  });
  for (const brand of ["", "Google", "ChatGPT"]) assert.deepEqual(await getContextualAds(brand), {});
  assert.equal(calls.length, 0);
  const ads = await getContextualAds("Claude");
  assert.deepEqual(calls.sort(), ["claude_detail", "claude_feed"]);
  assert.equal(ads.feed[0].id, 4);
  assert.equal(ads.detail[0].id, 5);
  assert.notEqual(ads.feed[0].link_url, ads.detail[0].link_url);
  calls.length = 0;
  const openai = await getContextualAds("OpenAI");
  assert.deepEqual(calls.sort(), ["openai_detail", "openai_feed"]);
  assert.equal(openai.detail[0].placement, "openai_detail");
  assert.notEqual(openai.feed[0].link_url, ads.feed[0].link_url);
  calls.length = 0;
  const gemini = await getContextualAds("Gemini", "catalog_top");
  assert.deepEqual(calls.sort(), ["gemini_detail", "gemini_feed"]);
  assert.equal(gemini.toolbar[0].placement, "gemini_feed");
  assert.equal(gemini.detail[0].placement, "gemini_detail");
  assert.equal(gemini.feed[0].link_url, referral);
  assert.equal(gemini.detail[0].link_url, referral);
  assert.equal(openai.feed[0].link_url, referral);
  context.mock.method(globalThis, "fetch", async () => Response.json({ enabled: false, items: [] }));
  assert.deepEqual(await getContextualAds("OpenAI"), { feed: undefined, detail: undefined });
});

test("inline and compact sponsors disclose sponsorship and preserve placement links", () => {
  const item = slot(4, "claude_detail");
  const html = renderToStaticMarkup(createElement(SponsorCard, { item, variant: "inline" }));
  assert.match(html, /赞助/);
  assert.match(html, /nofollow sponsored/);
  assert.match(html, /placement=claude_detail/);
  assert.doesNotMatch(html, /Line details|sponsor-watermark/);
  const compact = renderToStaticMarkup(createElement(SponsorCard, { item, variant: "compact" }));
  assert.match(compact, /赞助/);
  assert.match(compact, /nofollow sponsored/);
  assert.match(compact, /placement=claude_detail/);
  assert.match(compact, /Claude API \/ Claude Code|Line details/);
  assert.doesNotMatch(compact, /sponsor-watermark/);
});

test("brand toolbar and dialog use their own campaigns and retain referral links", async (context) => {
  const calls = [];
  context.mock.method(globalThis, "fetch", async (url) => {
    const placement = new URL(url).searchParams.get("placement");
    calls.push(placement);
    const item = slot(8, placement);
    if (placement.startsWith("claude_")) {
      item.sponsor_name = "Sidrune AI";
      item.title = "Claude API / Claude Code";
      item.description = "";
    } else {
      item.sponsor_name = "LLMPort";
    }
    return Response.json({ enabled: true, items: [item] });
  });
  const claude = await getContextualAds("Claude", "catalog_top");
  assert.equal(claude.feed[0].placement, "claude_feed");
  assert.equal(claude.detail[0].placement, "claude_detail");
  assert.equal(claude.toolbar[0].sponsor_name, "Sidrune AI");
  assert.equal(claude.feed[0].title, "Claude 多线路 0.25–4.5x");
  assert.match(claude.feed[0].description, /Claude Code · 13 条自营线路/);
  assert.match(claude.feed[0].description, /分组计费倍率，非官方折扣/);
  assert.equal(claude.feed[0].link_url, slot(8, "claude_feed").link_url);
  assert.equal(claude.detail[0].link_url, slot(8, "claude_detail").link_url);
  assert.deepEqual(calls.sort(), ["claude_detail", "claude_feed"]);
  calls.length = 0;
  const openai = await getContextualAds("OpenAI", "product_offers");
  assert.equal(openai.feed[0].placement, "openai_feed");
  assert.equal(openai.toolbar[0].placement, "openai_feed");
  assert.equal(openai.toolbar[0].sponsor_name, "LLMPort");
  assert.deepEqual(calls.sort(), ["openai_detail", "openai_feed"]);
  calls.length = 0;
  const generic = await getContextualAds("", "catalog_top");
  assert.equal(generic.feed[0].placement, "catalog_top");
  assert.equal(generic.toolbar[0].sponsor_name, "LLMPort");
  assert.deepEqual(calls, ["catalog_top"]);
  context.mock.method(globalThis, "fetch", async () => Response.json({ enabled: false, items: [] }));
  assert.equal((await getContextualAds("", "catalog_top")).feed, undefined);
});

for (const brand of ["Claude", "OpenAI", "Gemini"]) {
  test(`${brand} slots never inherit generic ads or each other's campaigns`, async (context) => {
    const prefix = brand.toLowerCase();
    const calls = [];
    let active = "";
    context.mock.method(globalThis, "fetch", async (url, options) => {
      const placement = new URL(url).searchParams.get("placement");
      calls.push([placement, options.cache]);
      if (!placement.startsWith(prefix + "_")) return Response.json({ enabled: true, items: [slot(8, placement)] });
      if (active === "error") return new Response("", { status: 503 });
      if (active === "disabled") return Response.json({ enabled: false, items: [slot(4, placement)] });
      if (active === "wrong") return Response.json({ enabled: true, items: [slot(8, "catalog_top")] });
      return Response.json({ enabled: true, items: active === placement ? [slot(4, placement)] : [] });
    });
    for (const page of ["catalog_top", "product_offers"]) {
      for (active of ["", prefix + "_feed", prefix + "_detail", "disabled", "wrong", "error"]) {
        calls.length = 0;
        const ads = await getContextualAds(brand, page);
        assert.deepEqual(calls, [[prefix + "_feed", "no-store"], [prefix + "_detail", "no-store"]]);
        assert.equal(ads.toolbar, ads.feed);
        assert.equal(ads.toolbar?.[0].placement, active === prefix + "_feed" ? active : undefined);
        assert.equal(ads.detail?.[0].placement, active === prefix + "_detail" ? active : undefined);
      }
    }
  });
}

test("Sidrune leads the uncategorized catalog while staying out of non-Claude brand pages", async (context) => {
  const sidrune = (placement) => ({ ...slot(8, placement), sponsor_name: "Sidrune AI" });
  context.mock.method(globalThis, "fetch", async (url) => {
    const placement = new URL(url).searchParams.get("placement");
    return Response.json({ enabled: true, items: [sidrune(placement)] });
  });
  for (const brand of ["OpenAI", "Gemini", "Grok", "Cursor"]) {
    for (const placement of ["catalog_top", "product_offers"]) {
      const ads = await getContextualAds(brand, placement);
      assert.equal(ads.feed, undefined);
      assert.equal(ads.detail, undefined);
      assert.equal(ads.toolbar, undefined);
    }
  }
  context.mock.method(globalThis, "fetch", async (url) => {
    const placement = new URL(url).searchParams.get("placement");
    return Response.json({
      enabled: true,
      items: [
        sidrune(placement),
        { ...slot(9, placement), sponsor_name: "LLMPort" },
        { ...slot(10, placement), sponsor_name: "DStar" },
      ],
    });
  });
  const generic = await getContextualAds("", "catalog_top");
  assert.deepEqual(generic.toolbar.map((item) => item.sponsor_name), ["Sidrune AI", "LLMPort", "DStar"]);
  assert.equal(generic.toolbar[0].id, 8);
  assert.equal(generic.feed, generic.toolbar);
  const grok = await getContextualAds("Grok", "catalog_top");
  assert.deepEqual(grok.toolbar.map((item) => item.sponsor_name), ["LLMPort", "DStar"]);
});

test("Claude card additions preserve later campaign edits and disabled ad slots", async (context) => {
  const item = { ...slot(4, "claude_feed"), sponsor_name: "Sidrune AI", title: "Updated campaign", description: "Updated terms", cta_text: "Custom action" };
  context.mock.method(globalThis, "fetch", async () => Response.json({ enabled: true, items: [item] }));
  assert.deepEqual((await getContextualAds("Claude", "catalog_top")).toolbar, [item]);
  context.mock.method(globalThis, "fetch", async () => Response.json({ enabled: false, items: [] }));
  assert.deepEqual(await getContextualAds("Claude", "catalog_top"), { feed: undefined, detail: undefined, toolbar: undefined });
});

test("directory sponsors keep branded themes, equal row heights, VIP #1 layout, and admin editor scroll reveal", () => {
  const directoryCss = readFileSync(new URL("../app/directory.css", import.meta.url), "utf8");
  const globalsCss = readFileSync(new URL("../app/globals.css", import.meta.url), "utf8");
  const promoAdmin = readFileSync(new URL("../components/promo-admin-panel.tsx", import.meta.url), "utf8");
  assert.doesNotMatch(directoryCss, /\.directory-sponsor\s+\.sponsor-compact\s*\{[^}]*background:\s*var\(--subtle\);\s*border:\s*0;/);
  assert.match(directoryCss, /\.directory-sponsor\s+\.sponsor-compact\s+\.sponsor-copy\s+h3\s*\{[^}]*grid-column:\s*1\s*\/\s*-1/);
  assert.match(directoryCss, /\.directory-sponsor\s+\.sponsor-compact:not\(\[data-sponsor="llmport"\]\):not\(\[data-sponsor="dstar"\]\):not\(\[data-sponsor="sidrune ai"\]\)/);
  assert.match(directoryCss, /\.directory-sponsor\.sponsor-group\s*\{\s*grid-auto-rows:\s*1fr;\s*\}/);
  assert.match(globalsCss, /\.sponsor-group:not\(\[data-count="1"\]\):not\(\[data-count="2"\]\)\s*>\s*:first-child\s*\{\s*grid-column:\s*1\s*\/\s*-1;\s*\}/);
  assert.match(globalsCss, /\[data-theme="dark"\]\s+\.sponsor-card\[data-sponsor="llmport"\]:not\(\.sponsor-banner\)/);
  assert.match(globalsCss, /\[data-theme="dark"\]\s+\.sponsor-card\[data-sponsor="dstar"\]\s+\.sponsor-disclosure/);
  assert.match(promoAdmin, /adFormRef\.current\?\.scrollIntoView/);
  assert.match(promoAdmin, /adTitleRef\.current\?\.focus/);
  assert.match(promoAdmin, /setAdFormOpenCount\(\(count\) => count \+ 1\)/);
});
