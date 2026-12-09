import assert from "node:assert/strict";
import test from "node:test";
import {
  changeTone,
  formatChangePercent,
  formatRate,
  isoWeeksInYear,
  parseReportWeek,
  reportDateRange,
  reportTitle,
  reportWeekLabel,
} from "../lib/weekly-report.ts";

test("isoWeeksInYear distinguishes 52-week and 53-week ISO years", () => {
  assert.equal(isoWeeksInYear(2026), 53);
  assert.equal(isoWeeksInYear(2025), 52);
  assert.equal(isoWeeksInYear(2020), 53);
  assert.equal(isoWeeksInYear(2024), 52);
  assert.equal(isoWeeksInYear(4), 53);
});

test("parseReportWeek accepts valid ISO weeks and rejects malformed or out-of-range weeks", () => {
  assert.deepEqual(parseReportWeek("2026-W49"), { year: 2026, week: 49 });
  assert.deepEqual(parseReportWeek("2026-W53"), { year: 2026, week: 53 });
  assert.deepEqual(parseReportWeek("2000-W01"), { year: 2000, week: 1 });
  assert.deepEqual(parseReportWeek("2100-W52"), { year: 2100, week: 52 });
  assert.equal(parseReportWeek("1999-W52"), null);
  assert.equal(parseReportWeek("2101-W01"), null);
  assert.equal(parseReportWeek("0001-W01"), null);
  assert.equal(parseReportWeek("0004-W53"), null);
  assert.equal(parseReportWeek("9999-W52"), null);
  assert.equal(parseReportWeek("2025-W53"), null);
  assert.equal(parseReportWeek("2026-W00"), null);
  assert.equal(parseReportWeek("2026-W54"), null);
  assert.equal(parseReportWeek("2026-W9"), null);
  assert.equal(parseReportWeek("not-a-week"), null);
  assert.equal(parseReportWeek(""), null);
  assert.equal(parseReportWeek(null), null);
});

test("report labels and Beijing-time date ranges format same-year and cross-year weeks", () => {
  assert.equal(reportWeekLabel(2026, 49), "2026 第49周");
  assert.equal(reportTitle(2026, 49), "AI 订阅价格周报 2026 第49周");
  // Mon 2026-11-30 00:00 CST -> Mon 2026-12-07 00:00 CST (inclusive Sun 2026-12-06)
  assert.equal(
    reportDateRange("2026-11-29T16:00:00Z", "2026-12-06T16:00:00Z"),
    "11月30日 – 12月6日"
  );
  // Cross-year ISO week: Mon 2025-12-29 00:00 CST -> Mon 2026-01-05 00:00 CST
  const cross = reportDateRange("2025-12-28T16:00:00Z", "2026-01-04T16:00:00Z");
  assert.match(cross, /2025年12月29日/);
  assert.match(cross, /2026年1月4日/);
  assert.equal(reportDateRange("bad", "bad"), "");
});

test("percent and rate formatters handle signs, zero and null", () => {
  assert.equal(formatChangePercent(-12.34), "−12.3%");
  assert.equal(formatChangePercent(5.66), "+5.7%");
  assert.equal(formatChangePercent(0), "0%");
  assert.equal(formatChangePercent(null), "—");

  assert.equal(changeTone(-1), "down");
  assert.equal(changeTone(1), "up");
  assert.equal(changeTone(0), "flat");
  assert.equal(changeTone(null), "none");

  assert.equal(formatRate(99.54), "99.5%");
  assert.equal(formatRate(100), "100%");
  assert.equal(formatRate(null), "—");
});
