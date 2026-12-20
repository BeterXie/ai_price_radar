import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import {
  buildQuickFeedbackPayload,
  submitQuickFeedback,
} from "../lib/offer-feedback.ts";
import { QuoteDetails } from "../components/brand-quotes.tsx";

const sampleOffer = {
  id: 88,
  product_slug: "chatgpt-plus",
  product_name: "ChatGPT Plus",
  shop_token: "shop-a",
  shop_name: "测试发卡店",
  source_platform: "16688",
  source_platform_label: "16688",
  source_kind: "platform",
  source_kind_label: "平台公开报价",
  original_name: "ChatGPT Plus 独享成品号",
  original_category: "ChatGPT",
  original_description: "自动发货，质保30天",
  description_available: true,
  goods_type: "account",
  price: "18.50",
  market_price: null,
  currency: "CNY",
  stock_count: 5,
  stock_status: "in_stock",
  stock_state: "in_stock",
  stock_confirmed: true,
  auto_delivery: true,
  tags: [],
  risk_flags: [],
  delivery_type: "finished_account",
  is_comparable: true,
  service_period: "one_month",
  warranty: "full_warranty",
  use_scenarios: [],
  item_fingerprint: "fp-1",
  low_price_warning: null,
  is_trusted_price: true,
  source_health: { score: 100, label: "正常", reasons: [] },
  source_url: "https://www.16688.store/goods/88",
  first_seen_at: "2026-12-01T00:00:00Z",
  last_seen_at: "2026-12-20T00:00:00Z",
  observed_at: "2026-12-20T00:00:00Z",
};

test("buildQuickFeedbackPayload maps quick actions to valid ReportCreate payloads", () => {
  const oos = buildQuickFeedbackPayload({ offerId: 88, productSlug: "chatgpt-plus", kind: "out_of_stock" });
  assert.equal(oos.offer_id, 88);
  assert.equal(oos.product_slug, "chatgpt-plus");
  assert.equal(oos.kind, "unavailable");
  assert.ok(oos.message.length >= 10);

  const delisted = buildQuickFeedbackPayload({ offerId: 88, productSlug: "", kind: "delisted" });
  assert.equal(delisted.kind, "unavailable");
  assert.equal("product_slug" in delisted, false);
  assert.ok(delisted.message.length >= 10);

  const wrong = buildQuickFeedbackPayload({ offerId: 88, productSlug: "INVALID SLUG!", kind: "misclassified" });
  assert.equal(wrong.kind, "misclassified");
  assert.equal("product_slug" in wrong, false);
  assert.ok(wrong.message.length >= 10);
});

test("submitQuickFeedback handles 201, 429, and server errors", async (context) => {
  const calls = [];
  context.mock.method(globalThis, "fetch", async (url, init) => {
    calls.push({ url, method: init?.method, body: init?.body });
    const parsed = JSON.parse(String(init?.body || "{}"));
    if (parsed.kind === "misclassified") return new Response("", { status: 201 });
    if (parsed.offer_id === 89) return new Response("", { status: 429 });
    return new Response("", { status: 500 });
  });

  const sent = await submitQuickFeedback(
    "https://api.test",
    buildQuickFeedbackPayload({ offerId: 88, productSlug: "chatgpt-plus", kind: "misclassified" }),
  );
  assert.equal(sent, "sent");

  const limitedFeedback = await submitQuickFeedback(
    "https://api.test",
    buildQuickFeedbackPayload({ offerId: 89, productSlug: "chatgpt-plus", kind: "out_of_stock" }),
  );
  assert.equal(limitedFeedback, "limited");

  const errorFeedback = await submitQuickFeedback(
    "https://api.test",
    buildQuickFeedbackPayload({ offerId: 88, productSlug: "chatgpt-plus", kind: "delisted" }),
  );
  assert.equal(errorFeedback, "error");
  assert.equal(calls.length, 3);
});

test("QuoteDetails exposes one-click feedback chips and never exposes a public live-verify trigger", () => {
  const html = renderToStaticMarkup(
    createElement(QuoteDetails, {
      quote: { offer: sampleOffer, slug: sampleOffer.product_slug, name: sampleOffer.product_name },
      view: "description",
      filterQuery: "",
      standalone: true,
    }),
  );
  assert.doesNotMatch(html, /立即核验库存/);
  assert.match(html, /已无货/);
  assert.match(html, /已下架/);
  assert.match(html, /分类不对/);
  assert.doesNotMatch(html, /quote-label-short/);
});
