import assert from "node:assert/strict";
import test from "node:test";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MarkdownView } from "../components/skills/markdown-view.tsx";
import { AlertBoard } from "../components/alert-board.tsx";
import { RELAY_CATALOG_HREF } from "../lib/catalog.ts";
import {
  ensureMetaDescription,
  formatSeoTitle,
  formatSeoTitleString,
  isIndexableSourceProduct,
  SEO_TITLE_BRAND,
} from "../lib/seo-text.ts";
import { metadata as accountMetadata } from "../app/account/page.tsx";
import { generateMetadata as skillMetadata } from "../app/skills/[slug]/page.tsx";
import { generateMetadata as shopMetadata } from "../app/shops/[token]/page.tsx";
import { generateMetadata as offerMetadata } from "../app/offers/[offerId]/page.tsx";
import { generateMetadata as skillsIndexMetadata } from "../app/skills/page.tsx";

function resolveRenderedTitle(title) {
  if (typeof title === "string") return `${title} · ${SEO_TITLE_BRAND}`;
  if (title && typeof title === "object" && "absolute" in title && typeof title.absolute === "string") {
    return title.absolute;
  }
  return "";
}

test("MarkdownView demotes body headings so pages keep a single primary H1 while preserving visual classes", () => {
  const html = renderToStaticMarkup(React.createElement(MarkdownView, {
    content: "# 一级标题\n## 二级标题\n### 三级标题\n#### 四级标题\n\n![](https://example.com/no-alt.png)",
  }));
  assert.doesNotMatch(html, /<h1[\s>]/, "Markdown body must not emit duplicate <h1>");
  assert.match(html, /<h2 class="md-h1 mt-8 mb-4 text-2xl font-bold tracking-tight text-\[color:var\(--foreground\)\] sm:text-3xl">一级标题<\/h2>/);
  assert.match(html, /<h3 class="mt-6 mb-3 text-xl font-bold tracking-tight text-\[color:var\(--foreground\)\] sm:text-2xl">二级标题<\/h3>/);
  assert.match(html, /<h4 class="mt-5 mb-2 text-lg font-bold text-\[color:var\(--foreground\)\] sm:text-xl">三级标题<\/h4>/);
  assert.match(html, /<h5 class="mt-4 mb-2 text-base font-bold text-\[color:var\(--foreground\)\]">四级标题<\/h5>/);
  assert.match(html, /<img[^>]+src="https:\/\/example\.com\/no-alt\.png"[^>]+alt="文章配图"/);
});

test("formatSeoTitle keeps short titles templated, omits suffix for medium titles, handles blanks and surrogate pairs", () => {
  const shortTitle = formatSeoTitle("ChatGPT Plus 比价");
  assert.equal(shortTitle, "ChatGPT Plus 比价");
  assert.ok(resolveRenderedTitle(shortTitle).length <= 60);

  const blankTitle = formatSeoTitle("   ");
  assert.deepEqual(blankTitle, { absolute: SEO_TITLE_BRAND });
  assert.equal(resolveRenderedTitle(blankTitle), SEO_TITLE_BRAND);

  const medium = "六个视频榜单全排第一，1080P 每秒 1.2 元：HappyWan 完整生成与编辑实测对比分析报告汇总";
  assert.ok(medium.length > 48 && medium.length <= 60, `medium len=${medium.length}`);
  const mediumRes = formatSeoTitle(medium);
  assert.deepEqual(mediumRes, { absolute: medium });

  const veryLong = "每小时约 0.19 美元，比上一代便宜 37.5%：Gemini Transcribe 1 上线，说话人分离却只剩 15 分钟完整解读报告";
  const capped = formatSeoTitleString(veryLong);
  assert.ok(capped.length <= 60, `expected <= 60 chars, got ${capped.length}: ${capped}`);
  assert.ok(capped.length >= 25);

  const prefix = "甲".repeat(58);
  assert.equal(formatSeoTitleString(prefix + "🚀后续"), prefix + "…");
});

test("long headlines preserve comparisons, units and model names without orphaned clauses", () => {
  const prices = formatSeoTitleString("只给模型一个 shell 和一块计价表：微软 Freehand 11 战全胜，每任务费用从 7.34 美元降到 3.73 美元");
  assert.match(prices, /Freehand.*7\.34\s*美元降到\s*3\.73\s*美元$/);
  const question = formatSeoTitleString("便宜档反超自家推理大号 1 分？Google 发布 Gemini 4 Hydrogen：输出每百万 token 7.5 美元，但 xhigh 档单次任务要花 13 分钟");
  assert.match(question, /Gemini 4 Hydrogen.*13\s*分钟$/);
  assert.equal(formatSeoTitleString("便宜档反超自家推理大号 1 分？ Google 发布 Gemini 4 Hydrogen：输出每百万 token 7.5 美元，但 xhigh 档单次任务要花 13 分钟"), question);
  assert.match(formatSeoTitleString("Gemini 4 Hydrogen 值得升级吗？" + "我们对比测试了不同版本的运行速度".repeat(4)), /^Gemini 4 Hydrogen/);
  assert.match(formatSeoTitleString("甲".repeat(38) + "Gemini 4 Hydrogen" + "乙".repeat(10)), /Gemini 4 Hydrogen/);
  assert.equal(formatSeoTitleString("甲".repeat(55) + "3.73 美元起售"), "甲".repeat(55) + "…");
  assert.equal(formatSeoTitleString("甲".repeat(56) + "12 个月订阅"), "甲".repeat(56) + "…");
  assert.equal(formatSeoTitleString("甲".repeat(48) + "从 7.34 美元降到 3.73 美元"), "甲".repeat(48) + "…");
  assert.equal(formatSeoTitleString("甲".repeat(35) + "（" + "乙".repeat(24) + "）"), "甲".repeat(35) + "…");
  assert.match(formatSeoTitleString("Gemini 4 值得升级吗? Gemini 3 的运行速度" + "甲".repeat(50)), /^Gemini 4/);
  assert.match(formatSeoTitleString("同样的预算，Gemini 4 Hydrogen 和 ChatGPT Plus" + "甲".repeat(45) + "？实测结果"), /Hydrogen/);
  assert.match(formatSeoTitleString("实测 Google Gemini 4 Hydrogen vs OpenAI ChatGPT Plus Performance Review"), /Hydrogen vs OpenAI ChatGPT Plus/);
  assert.doesNotMatch(formatSeoTitleString("“值得升级吗？”Gemini 4 Hydrogen" + "甲".repeat(45)), /^”/);
  assert.match(formatSeoTitleString("Gr0k Plus 稳定特殊渠道月卡独享成品号1（1~3个月，稳定度100%，不支持Gr0k Bot、X，质保24小时） · 测试店铺"), /质保24小时）/);
  assert.ok([prices, question].every((title) => title.length <= 60));
  assert.match(formatSeoTitleString("无标点".repeat(30)), /…$/);
});

test("ensureMetaDescription fills missing or short descriptions, preserves editorial fallback, and handles surrogate pairs", () => {
  const fromEmpty = ensureMetaDescription("", "");
  assert.ok(fromEmpty.length >= 65 && fromEmpty.length <= 155, `len=${fromEmpty.length}`);

  const ultraShort = ensureMetaDescription("简介");
  assert.ok(ultraShort.length >= 65 && ultraShort.length <= 155, `ultraShort len=${ultraShort.length}: ${ultraShort}`);

  const tutorialFallback = "完整中文操作教程、配置步骤、常见问题排查与实测体验记录，帮助开发者快速上手并避坑。";
  const shortTutorial = ensureMetaDescription("快速上手。", tutorialFallback, "含命令清单与配置示例。");
  assert.ok(shortTutorial.length >= 65 && shortTutorial.length <= 155, `tutorial len=${shortTutorial.length}`);
  assert.ok(shortTutorial.includes("完整中文操作教程"));
  assert.ok(!shortTutorial.includes("现货库存"), "tutorial fallback should avoid shop inventory copy");

  const emojiDesc = `${"乙".repeat(153)}🚀尾巴说明`;
  const trimmedEmoji = ensureMetaDescription(emojiDesc);
  assert.ok(trimmedEmoji.length <= 155, `len=${trimmedEmoji.length}`);
  for (let i = 0; i < trimmedEmoji.length; i += 1) {
    const code = trimmedEmoji.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff) {
      const next = trimmedEmoji.charCodeAt(i + 1);
      assert.ok(next >= 0xdc00 && next <= 0xdfff, "description must not contain lone high surrogate");
    }
  }
});

test("source product indexability threshold is shared consistently", () => {
  assert.equal(isIndexableSourceProduct(0), false);
  assert.equal(isIndexableSourceProduct(1), false);
  assert.equal(isIndexableSourceProduct(2), true);
  assert.equal(isIndexableSourceProduct(undefined), false);
});

test("canonical relay href, account noindex, skills index query noindex, and alert offer nofollow", async () => {
  assert.equal(RELAY_CATALOG_HREF, "/relays");
  assert.deepEqual(accountMetadata.robots, { index: false, follow: true });

  const cleanSkills = await skillsIndexMetadata({ searchParams: Promise.resolve({}) });
  assert.deepEqual(cleanSkills.robots, { index: true, follow: true });
  const filteredSkills = await skillsIndexMetadata({ searchParams: Promise.resolve({ kind: "benchmark" }) });
  assert.deepEqual(filteredSkills.robots, { index: false, follow: true });

  const html = renderToStaticMarkup(React.createElement(AlertBoard, {
    view: "drops",
    initialNow: Date.parse("2026-12-14T12:00:00Z"),
    report: {
      schema_version: "price-radar.alerts.v1",
      snapshot_id: 1,
      published_at: "2026-12-14T11:55:00Z",
      stale_offer_hours: 12,
      drops: [{
        offer_id: 42, product_name: "ChatGPT Plus", product_slug: "chatgpt-plus", shop_name: "Test Shop",
        price: "99.00", old_price: "120.00", diff: "-21.00", percent_change: -17.5, currency: "CNY",
        observed_at: "2026-12-14T11:50:00Z",
      }],
      rises: [],
      team: [],
    },
  }));
  const offerLinks = [...html.matchAll(/<a[^>]+href="\/offers\/42"[^>]*>/g)].map((m) => m[0]);
  assert.ok(offerLinks.length >= 2);
  assert.ok(offerLinks.every((tag) => tag.includes('rel="nofollow"')), offerLinks.join("\n"));
});

test("dynamic skill, shop, and offer metadata keep rendered titles concise and descriptions substantial", async (context) => {
  context.mock.method(globalThis, "fetch", async (url) => {
    const path = new URL(String(url)).pathname;
    if (path.endsWith("/api/v1/skills/long-slug")) {
      return Response.json({
        slug: "long-slug",
        title: "每小时约 0.19 美元，比上一代便宜 37.5%：Gemini Transcribe 1 上线，说话人分离却只剩 15 分钟",
        summary: "",
        subtitle: "",
        created_at: "2026-12-14T00:00:00Z",
        updated_at: "2026-12-14T00:00:00Z",
        author_name: "Author",
        author_url: "",
        tags: ["AI"],
        content_markdown: "# Body H1",
      });
    }
    if (path.endsWith("/api/v1/shops/demo")) {
      return Response.json({
        token: "demo",
        name: "007的小铺",
        source_platform_label: "链动小铺",
        offer_count: 12,
        products: [
          { slug: "chatgpt-plus", display_name: "ChatGPT Plus", offer_count: 4 },
          { slug: "claude-pro", display_name: "Claude Pro", offer_count: 3 },
        ],
      });
    }
    if (path.endsWith("/api/v1/offers/99")) {
      return Response.json({
        id: 99,
        original_name: "ChatGPT Plus 官方直充独享账号 1个月 质保30天 自动发货 现货秒发 超长标题测试后缀说明文字",
        shop_name: "极速数字商店",
        source_platform_label: "链动小铺",
      });
    }
    return new Response("not found", { status: 404 });
  });

  const skillMeta = await skillMetadata({ params: Promise.resolve({ slug: "long-slug" }) });
  const skillTitleText = resolveRenderedTitle(skillMeta.title);
  assert.ok(skillTitleText.includes("Gemini Transcribe 1"), `unexpected skill title: ${skillTitleText}`);
  assert.match(skillTitleText, /15\s*分钟$/);
  assert.equal(skillMeta.openGraph.title, skillTitleText);
  assert.equal(skillMeta.twitter.title, skillTitleText);
  assert.ok(!skillTitleText.includes("AI 技能实验室"));
  assert.ok(skillTitleText.length <= 60, `skill title len=${skillTitleText.length}: ${skillTitleText}`);
  assert.ok((skillMeta.description || "").length >= 65, `skill desc len=${(skillMeta.description || "").length}`);

  const shopMeta = await shopMetadata({ params: Promise.resolve({ token: "demo" }), searchParams: Promise.resolve({}) });
  const shopTitleText = resolveRenderedTitle(shopMeta.title);
  assert.ok(shopTitleText.includes("007的小铺"), `unexpected shop title: ${shopTitleText}`);
  assert.ok(shopTitleText.length <= 60, `shop title len=${shopTitleText.length}: ${shopTitleText}`);
  assert.ok((shopMeta.description || "").length >= 65 && (shopMeta.description || "").length <= 155, `shop desc len=${(shopMeta.description || "").length}`);

  const offerMeta = await offerMetadata({ params: Promise.resolve({ offerId: "99" }) });
  const offerTitleText = resolveRenderedTitle(offerMeta.title);
  assert.ok(offerTitleText.includes("ChatGPT Plus"), `unexpected offer title: ${offerTitleText}`);
  assert.ok(offerTitleText.length <= 60, `offer title len=${offerTitleText.length}: ${offerTitleText}`);
  assert.ok((offerMeta.description || "").length >= 65, `offer desc len=${(offerMeta.description || "").length}`);
});
