import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import {
  formatSignalCount,
  formatSignalDays,
  formatSignalShare,
  shopSignalItems,
  shopSignalSummary,
} from "../lib/shop-signals.ts";
import { ShopSignalsPanel, ShopSignalsSummary } from "../components/shop-signals.tsx";

const fullSignals = {
  computed_at: "2026-12-09T12:00:00Z",
  listed_days: 100,
  offer_lifetime: { window_days: 90, median_days: 20.4, sample_size: 12 },
  churn: { window_days: 30, new_count: 3, gone_count: 1, sample_size: 10 },
  price_changes: { window_days: 30, change_count: 6, per_offer: 1.5, offer_sample_size: 4 },
  low_price: { flagged_count: 1, share: 0.25, sample_size: 4 },
  warranty_mix: [
    { warranty: "seven_days", count: 3 },
    { warranty: "unknown", count: 1 },
  ],
  warranty_sample_size: 4,
  auto_delivery: { auto_count: 3, manual_count: 0, unknown_count: 1, share: 0.75, sample_size: 4 },
  corrections: { total: 2, resolved: 1, merchant_responded: 1 },
};

const emptySignals = {
  computed_at: "2026-12-09T12:00:00Z",
  listed_days: 0,
  offer_lifetime: { window_days: 90, median_days: null, sample_size: 0 },
  churn: { window_days: 30, new_count: null, gone_count: null, sample_size: 0 },
  price_changes: { window_days: 30, change_count: null, per_offer: null, offer_sample_size: 0 },
  low_price: { flagged_count: 0, share: null, sample_size: 0 },
  warranty_mix: [],
  warranty_sample_size: 0,
  auto_delivery: { auto_count: 0, manual_count: 0, unknown_count: 0, share: null, sample_size: 0 },
  corrections: { total: 0, resolved: 0, merchant_responded: 0 },
};

test("formatters handle null, fractional, sub-1% and integer values", () => {
  assert.equal(formatSignalDays(null), "数据不足");
  assert.equal(formatSignalDays(0.4), "不足 1 天");
  assert.equal(formatSignalDays(3.46), "3.5 天");
  assert.equal(formatSignalDays(20.4), "20 天");

  assert.equal(formatSignalShare(null), "数据不足");
  assert.equal(formatSignalShare(0), "0%");
  assert.equal(formatSignalShare(0.004), "<1%");
  assert.equal(formatSignalShare(0.25), "25%");

  assert.equal(formatSignalCount(null, "次"), "数据不足");
  assert.equal(formatSignalCount(0, "条"), "0 条");
});

test("shopSignalItems renders all 8 transparent metrics with sample sizes", () => {
  const items = shopSignalItems(fullSignals);
  assert.equal(items.length, 8);
  assert.equal(items[0].value, "100 天");
  assert.equal(items[1].value, "20 天");
  assert.match(items[1].detail, /样本 12 条报价/);
  assert.equal(items[2].value, "3 / 1");
  assert.equal(items[3].value, "6 次");
  assert.equal(items[4].value, "25%");
  assert.equal(items[5].value, "75%");
  assert.equal(items[7].value, "2 条");
  assert.match(items[7].detail, /已处理 1 · 商家回应 1/);
});

test("empty signals show explicit insufficient-data placeholders", () => {
  const items = shopSignalItems(emptySignals);
  assert.equal(items[1].value, "数据不足");
  assert.equal(items[2].value, "数据不足");
  assert.equal(items[3].value, "数据不足");
  assert.equal(items[4].value, "数据不足");
  assert.equal(items[5].value, "数据不足");
  assert.equal(items[6].value, "数据不足");
  assert.equal(items[7].value, "0 条");
});

test("summary and panel render methodology and shop links without composite scores", () => {
  assert.deepEqual(shopSignalSummary(null), []);
  assert.deepEqual(shopSignalSummary(fullSignals), [
    "已收录 100 天",
    "报价存活中位 20 天",
    "纠错 2 条（已处理 1）",
  ]);
  const panelHtml = renderToStaticMarkup(createElement(ShopSignalsPanel, { signals: fullSignals }));
  assert.match(panelHtml, /店铺信号/);
  assert.match(panelHtml, /\/methodology#shop-signals/);
  const summaryHtml = renderToStaticMarkup(
    createElement(ShopSignalsSummary, { signals: emptySignals, shopToken: "demo-shop" })
  );
  assert.match(summaryHtml, /\/shops\/demo-shop#shop-signals/);
  assert.match(summaryHtml, /暂无纠错记录/);
});
