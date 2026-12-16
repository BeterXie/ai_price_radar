import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { PriceHistory, linePath } from "../components/price-history.tsx";
import { trendWindow } from "../components/trend-chart.tsx";
import { sortQuotes } from "../components/home-quotes.tsx";
import { exactTime, relativeTime } from "../lib/format.ts";

// A missing UTC offset must not be interpreted in this test process's local zone.
process.env.TZ = "Asia/Shanghai";

test("the price window counts UTC calendar days, keeps gaps and excludes future dates", () => {
  const point = (day, price) => ({
    bucket_at: `2026-12-${day}T00:00:00Z`,
    trusted_lowest_price: price,
    price_currency: "CNY",
  });
  const values = [point("16", "82"), point("09", "94"), point("10", "89"), point("11", null), point("17", "88")];
  const now = Date.parse("2026-12-16T18:15:00Z");
  const gap = Array(5).fill(null);
  assert.deepEqual(trendWindow(values, 7, now).map(p => p.price), [89, ...gap, 82]);
  assert.deepEqual(trendWindow(values, 30, now).map(p => p.price), [94, 89, ...gap, 82]);
  const sparse = trendWindow([point("10", "90"), point("16", "81")], 7, now);
  assert.deepEqual(sparse.map(p => p.price), [90, ...gap, 81]);
  assert.equal(sparse[1].observed, false);
  assert.equal(trendWindow(values, 7, now)[1].observed, true);
  assert.doesNotMatch(linePath(sparse.map(p => p.price), sparse.map((_, i) => i), 0, 100, 100), /L/);
});

test("history ignores invalid buckets and interprets unzoned SQLite times in UTC", () => {
  const series = ["2026-12-10T00:00:00", "invalid", "2026-12-15T00:00:00"].map(bucket_at => ({
    bucket_at, trusted_lowest_price: "88", median_price: "89", price_currency: "CNY", in_stock_count: 1,
  }));
  const render = points => renderToStaticMarkup(createElement(PriceHistory, { points }));
  assert.match(render(series), /12月10日.*12月15日/s);
  assert.match(render([series[1], series[1]]), /历史数据不足/);
});

test("the line and fill never connect through an unknown observation", () => {
  const values = [5, 8, null, 4, 7];
  const xs = [0, 25, 50, 75, 100];
  assert.equal(linePath(values, xs, 0, 10, 100), "M0.00 50.00 L25.00 20.00M75.00 60.00 L100.00 30.00");
  assert.equal(linePath(values, xs, 0, 10, 100, true), "M0.00 50.00 L25.00 20.00 L25.00 100 L0.00 100 ZM75.00 60.00 L100.00 30.00 L100.00 100 L75.00 100 Z");
});

test("sorting leaves the original order intact and puts missing values last", () => {
  const rows = [
    { lowest_price: null, last_updated_at: null },
    { lowest_price: "100", last_updated_at: "2026-12-16T06:00:00" },
    { lowest_price: "23.91", last_updated_at: "2026-12-16T10:00:00+08:00" },
  ];
  const prices = sort => sortQuotes(rows, sort).map(p => p.lowest_price);
  assert.deepEqual(prices("低价优先"), ["23.91", "100", null]);
  assert.deepEqual(prices("最近更新"), ["100", "23.91", null]);
  assert.deepEqual(prices("综合"), [null, "100", "23.91"]);
});

test("UTC datetimes returned by SQLite and explicit offsets display the same observation", () => {
  const now = Date.parse("2026-12-16T12:05:00Z");
  for (const time of ["2026-12-16T12:00:00.000000", "2026-12-16T12:00:00Z", "2026-12-16T20:00:00+08:00"]) {
    assert.equal(relativeTime(time, now), "5 分钟前");
    assert.equal(exactTime(time), "2026-12-16 20:00 北京时间");
  }
});
