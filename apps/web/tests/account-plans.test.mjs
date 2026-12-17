import assert from "node:assert/strict";
import test from "node:test";
import { BRAND_TABS, PRODUCT_CATEGORIES, PRODUCT_TABS, storefrontPlans } from "../lib/catalog.ts";

test("primary storefront promotes popular plans without changing catalog identities or admin order", () => {
  const snapshot = structuredClone(PRODUCT_TABS);
  for (const [brand, labels] of Object.entries({
    MUSE: ["账号 / 成品号", "邀请码 / 激活码", "API Key / 额度", "订阅等级待确认"],
    OpenAI: ["Plus", "Pro 100 / 5x", "Business / Team", "Free", "Go", "Pro 200 / 20x", "Pro 500"],
    Gemini: ["AI Pro", "AI Plus", "Ultra 5x", "Ultra 20x"],
  })) {
    const tabs = storefrontPlans(brand);
    const firstRow = brand === "MUSE" ? tabs : tabs.filter(tab => !tab.other);
    assert.deepEqual(firstRow.slice(0, labels.length).map(tab => tab.label), labels);
    assert.deepEqual(new Set(tabs), new Set(PRODUCT_TABS[brand]));
    assert.equal(tabs.length, PRODUCT_TABS[brand].length);
  }
  assert.deepEqual(storefrontPlans("Claude"), PRODUCT_TABS.Claude);
  assert.deepEqual(PRODUCT_TABS, snapshot);
});

test("official plan filters exclude merchant labels and uncertain tiers", () => {
  assert.deepEqual(PRODUCT_TABS.OpenAI.filter((tab) => !tab.other).map((tab) => tab.label), [
    "Free", "Plus", "Go", "Pro 100 / 5x", "Pro 200 / 20x", "Pro 500", "Business / Team", "Edu", "Enterprise",
  ]);
  assert.deepEqual(PRODUCT_TABS.Claude.filter((tab) => !tab.other).map((tab) => tab.label), [
    "Pro", "Max 5x", "Max 20x", "Team", "Enterprise",
  ]);
});

test("MUSE and JEV have separate filters without invented official plans", () => {
  for (const brand of ["MUSE", "JEV"]) {
    assert.ok(BRAND_TABS.includes(brand));
    const tabs = PRODUCT_TABS[brand];
    assert.ok(tabs.every((tab) => tab.other));
    assert.ok(tabs.some((tab) => tab.slug === `${brand.toLowerCase()}-account`));
    assert.ok(tabs.some((tab) => tab.slug === `${brand.toLowerCase()}-invite`));
    assert.ok(tabs.some((tab) => tab.slug === `${brand.toLowerCase()}-api-credit`));
  }
});

test("auxiliary catalog families expose stable product filters", () => {
  const families = {
    "邮箱": ["email-gmail", "email-outlook", "email-education", "email-icloud", "email-account"],
    "接码 / 验证": ["chatgpt-access-service", "verification-google", "verification-claude", "verification-cursor", "muse-access-service", "jev-access-service", "verification-social", "verification-paypal", "verification-general", "verification-kyc"],
    "虚拟卡": ["virtual-card"],
    "礼品卡": ["gift-card"],
    "社媒账号": ["social-media-account"],
    "Apple ID": ["apple-id-account"],
    VPS: ["vps"],
  };
  for (const [family, slugs] of Object.entries(families)) {
    assert.ok(PRODUCT_CATEGORIES.includes(family));
    assert.deepEqual(PRODUCT_TABS[family].map((tab) => tab.slug), slugs);
    assert.ok(PRODUCT_TABS[family].every((tab) => tab.other));
  }
});
