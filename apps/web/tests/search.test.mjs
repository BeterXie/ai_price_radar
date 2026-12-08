import assert from "node:assert/strict";
import test from "node:test";
import { buildFilterHref, buildSearchHref, highlightMatchSegments, normalizeSearchQuery } from "../lib/search.ts";
import { closeFilterDisclosure, resolvePricePresetClick } from "../components/offer-filter-enhancer.tsx";

test("search normalizes pasted full-width text, whitespace and invisible characters", () => {
  assert.equal(normalizeSearchQuery("  Ｃｌａｕｄｅ\u200b\u3000Ｍａｘ５ｘ\n微风  "), "Claude Max5x 微风");
  assert.equal(normalizeSearchQuery(" %_ "), "%_");
});

test("search keeps the selected product and filters but resets pagination", () => {
  const url = new URL(buildSearchHref("/products/claude-pro", " Ｍａｘ 微风 ", {
    q: "old", source_platform: "16688", comparable: "false", in_stock: "true", period: "one_month", page: "3", offset: "60", snapshot: "99",
  }), "https://example.test");
  assert.equal(url.pathname, "/products/claude-pro");
  assert.deepEqual(Object.fromEntries(url.searchParams), {
    source_platform: "16688", comparable: "false", in_stock: "true", period: "one_month", q: "Max 微风",
  });
});

test("clearing a query preserves the brand and price range", () => {
  assert.equal(buildSearchHref("/products", " \u200b ", { q: "old", brand: "OpenAI", min_price: "20", max_price: "100" }), "/products?brand=OpenAI&min_price=20&max_price=100");
  assert.equal(buildSearchHref("/products", ""), "/products");
});

test("buildFilterHref toggles individual filters cleanly and preserves explicit comparable=true", () => {
  const base = { q: "真机cdk", in_stock: "true", period: "one_month", page: "2", offset: "30", snapshot: "9" };
  const added = new URL(buildFilterHref("/products", base, { warranty: "covered", sort: "price_desc" }), "https://example.test");
  assert.deepEqual(Object.fromEntries(added.searchParams), {
    q: "真机cdk", in_stock: "true", period: "one_month", warranty: "covered", sort: "price_desc",
  });
  const locked = new URL(buildFilterHref("/products", { ...base, comparable: "true" }, { sort: "price_asc" }), "https://example.test");
  assert.equal(locked.searchParams.get("comparable"), "true");
  assert.equal(locked.searchParams.get("sort"), "price_asc");
  const explicitUpdate = new URL(buildFilterHref("/products", { q: "反重力", comparable: "false" }, { comparable: "true" }), "https://example.test");
  assert.equal(explicitUpdate.searchParams.get("comparable"), "true");
  const removed = new URL(buildFilterHref("/products", { ...base, warranty: "covered" }, { period: null, in_stock: null }), "https://example.test");
  assert.deepEqual(Object.fromEntries(removed.searchParams), {
    q: "真机cdk", warranty: "covered",
  });
});

test("highlightMatchSegments splits matched CJK, ASCII case-insensitive, combining marks, casefold, and emoji spans safely", () => {
  const segments = highlightMatchSegments("本商品为【美国真机 Mac mini 云托管空席位ＣＤＫ 兑换码】", ["真机", "cdk", "兑换码"]);
  assert.deepEqual(
    segments.filter((seg) => seg.matched).map((seg) => seg.text),
    ["真机", "ＣＤＫ", "兑换码"],
  );
  assert.equal(segments.map((seg) => seg.text).join(""), "本商品为【美国真机 Mac mini 云托管空席位ＣＤＫ 兑换码】");
  // Adjacent matches merge into a single clean highlight span
  const adjacent = highlightMatchSegments("真机ＣＤＫ兑换码", ["cdk", "兑换码"]);
  assert.deepEqual(adjacent.filter((seg) => seg.matched).map((seg) => seg.text), ["ＣＤＫ兑换码"]);
  // Leading emoji surrogate pairs must not shift highlight offsets
  const emojiText = "🎁 宝贝详情：为人工真机注册，提供卡密格式交付 🚀";
  const emojiSegs = highlightMatchSegments(emojiText, ["真机", "卡密"]);
  assert.deepEqual(emojiSegs.filter((seg) => seg.matched).map((seg) => seg.text), ["真机", "卡密"]);
  assert.equal(emojiSegs.map((seg) => seg.text).join(""), emojiText);
  // Combining marks, Katakana voice marks, Hangul Jamo (standard + compatibility ㄱㅏ),
  // Greek final sigma & iota subscript (ᾳ -> αι), and German ß -> ss casefold
  const combining = highlightMatchSegments("Cafe\u0301 ｶﾞ \u1100\u1161 \u3131\u314f ς ᾳ Straße", ["café", "ガ", "가", "σ", "αι", "strasse"]);
  assert.deepEqual(combining.filter((seg) => seg.matched).map((seg) => seg.text), ["Cafe\u0301", "ｶﾞ", "\u1100\u1161", "\u3131\u314f", "ς", "ᾳ", "Straße"]);
  assert.equal(combining.map((seg) => seg.text).join(""), "Cafe\u0301 ｶﾞ \u1100\u1161 \u3131\u314f ς ᾳ Straße");
  // Reverse compatibility Jamo query against precomposed Hangul syllable
  const reverseCompat = highlightMatchSegments("专供 가 服务", ["\u3131\u314f"]);
  assert.deepEqual(reverseCompat.filter((seg) => seg.matched).map((seg) => seg.text), ["가"]);
  assert.deepEqual(highlightMatchSegments("普通描述", ["不存在"]), [{ text: "普通描述", matched: false }]);
});

test("closeFilterDisclosure restores focus to summary on Escape from inside, not on outside click", () => {
  let focused = 0;
  const inputNode = {};
  const outsideNode = {};
  const disclosure = {
    open: true,
    contains(node) { return node === inputNode; },
    querySelector(selector) {
      assert.equal(selector, ":scope > summary");
      return { focus() { focused += 1; } };
    },
  };

  // Escape while focused inside restores focus to summary
  assert.equal(closeFilterDisclosure(disclosure, inputNode, true), true);
  assert.equal(disclosure.open, false);
  assert.equal(focused, 1);

  // Outside click / non-restore close must not steal focus
  disclosure.open = true;
  assert.equal(closeFilterDisclosure(disclosure, outsideNode, true), false);
  assert.equal(disclosure.open, false);
  assert.equal(focused, 1);

  disclosure.open = true;
  assert.equal(closeFilterDisclosure(disclosure, inputNode, false), false);
  assert.equal(disclosure.open, false);
  assert.equal(focused, 1);
});

test("resolvePricePresetClick re-applies preset after manual input edit instead of clearing", () => {
  const preset = { label: "¥20–50", min: "20", max: "50" };
  // Initial click selects preset
  assert.deepEqual(resolvePricePresetClick("", "", preset), { min: "20", max: "50" });
  // Clicking again while inputs match preset toggles it off
  assert.deepEqual(resolvePricePresetClick("20", "50", preset), { min: "", max: "" });
  // After manual edit (max changed from 50 to 100), clicking preset re-applies 20-50
  assert.deepEqual(resolvePricePresetClick("20", "100", preset), { min: "20", max: "50" });
});
