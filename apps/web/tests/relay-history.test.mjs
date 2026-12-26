import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import {
  dayLabel, dayTone, durationLabel, historyAvailability, incidentDetail, incidentPeriod, incidentTitle, shortDate, shortTime,
} from "../lib/relay-history.ts";
import { RelayHistoryPanel } from "../components/relay-history.tsx";
import { RelayStationCard } from "../components/relay-station-card.tsx";

const day = (values = {}) => ({
  date: "2026-12-09", sample_count: 24, success_count: 24, diagnostic_count: 0, availability: 100,
  candy_passed_count: 20, candy_failed_count: 2, candy_pass_rate: 90.91, latency_p50_ms: 1200, first_token_p50_ms: 900,
  ...values,
});

test("day tone follows availability thresholds and keeps empty days distinct", () => {
  assert.equal(dayTone(day()), "good");
  assert.equal(dayTone(day({ availability: 99 })), "good");
  assert.equal(dayTone(day({ availability: 95.83 })), "degraded");
  assert.equal(dayTone(day({ availability: 90 })), "degraded");
  assert.equal(dayTone(day({ availability: 89.99 })), "bad");
  assert.equal(dayTone(day({ availability: 0, success_count: 0 })), "bad");
  assert.equal(dayTone(day({ sample_count: 0, success_count: 0, availability: null })), "empty");
  assert.equal(dayTone(day({ sample_count: 0, success_count: 0, availability: null, diagnostic_count: 3 })), "diagnostic");
  assert.equal(dayTone(undefined), "empty");
});

test("day labels expose date, availability and candy pass counts", () => {
  assert.equal(shortDate("2026-01-05"), "1月5日");
  assert.equal(dayLabel(day({ availability: 95.83, success_count: 23 })), "12月9日 · 可用率 95.83%（23/24） · 糖果 20/22 通过");
  assert.equal(dayLabel(day({ candy_passed_count: 0, candy_failed_count: 0, candy_pass_rate: null })), "12月9日 · 可用率 100%（24/24）");
  assert.equal(dayLabel(day({ sample_count: 0, success_count: 0, availability: null })), "12月9日 · 无检测");
  assert.equal(dayLabel(day({ sample_count: 0, success_count: 0, availability: null, diagnostic_count: 2 })), "12月9日 · 仅配置诊断 2 次");
});

test("window availability is weighted by samples and null without samples", () => {
  assert.equal(historyAvailability([day({ sample_count: 24, success_count: 24 }), day({ sample_count: 6, success_count: 3 })]), 90);
  assert.equal(historyAvailability([day({ sample_count: 0, success_count: 0, availability: null })]), null);
});

test("incident copy covers resolved and ongoing outages and candy runs", () => {
  const outage = {
    kind: "outage", started_at: "2026-12-08T06:00:00Z", last_failed_at: "2026-12-08T08:00:00Z",
    ended_at: "2026-12-08T09:00:00Z", ongoing: false, probe_count: 3, status: "unhealthy", http_status_class: "5xx",
  };
  assert.equal(shortTime(outage.started_at), "12-08 14:00");
  assert.equal(incidentTitle(outage), "服务中断");
  assert.equal(incidentDetail(outage), "连续 3 次失败 · 接口异常 · HTTP 5xx");
  assert.equal(incidentPeriod(outage), "12-08 14:00 起 · 约 3 小时后恢复");
  assert.equal(incidentPeriod({ ...outage, ended_at: null, ongoing: true }), "12-08 14:00 起 · 持续中");
  assert.equal(incidentDetail({ ...outage, status: "timeout", http_status_class: null }), "连续 3 次失败 · 请求超时");
  const candy = { ...outage, kind: "candy_degradation", status: null, http_status_class: null };
  assert.equal(incidentTitle(candy), "糖果题连续答错");
  assert.equal(incidentDetail(candy), "连续 3 次");
  assert.equal(durationLabel("2026-12-08T06:00:00Z", "2026-12-08T06:20:00Z"), "20 分钟");
  assert.equal(durationLabel("2026-12-01T06:00:00Z", "2026-12-08T06:00:00Z"), "7 天");
});

test("history panel renders a stable loading strip labelled with the probe model", () => {
  const html = renderToStaticMarkup(createElement(RelayHistoryPanel, { stationId: 7, probeModel: "gpt-test" }));
  assert.match(html, /近 30 天/);
  assert.match(html, /gpt-test/);
  assert.equal((html.match(/data-tone="loading"/g) || []).length, 30);
  assert.match(html, /正在加载/);
});

test("station card does not load history or model catalog before details are opened", () => {
  const station = {
    id: 1, name: "Relay", url: "https://relay.example.com", updated_at: null, price_note: "按量", billing_note: "", is_sponsored: true,
    supported_models: [], tags: [], groups: [], description: "", tagline: "",
    model_catalog: {
      status: "ok",
      checked_at: "2026-12-09T00:00:00Z",
      synced_at: "2026-12-09T00:00:00Z",
      models: [{ id: "gpt-test", name: "GPT Test", description: "", provider: "openai", capabilities: [] }],
      group_catalog: { status: "not_checked", groups: [] },
    },
    health: { status: "healthy", probe_model: "gpt-test", probe_protocol: "openai", checked_at: null, recent_samples: [] },
  };
  for (const view of ["card", "list"]) {
    const html = renderToStaticMarkup(createElement(RelayStationCard, { station, view, initialNow: 0 }));
    const overview = html.split('<details')[0];
    assert.match(html, /data-sponsored="true"/);
    assert.match(overview, /class="ad-badge">赞助<\/span>/);
    assert.match(overview, /relay-metrics/);
    assert.match(overview, /relay-group-picker/);
    assert.equal((overview.match(/data-tone="empty"/g) || []).length, 60);
    assert.match(html, /relay-description/);
    assert.doesNotMatch(html, /relay-30d/);
    assert.doesNotMatch(html, /密钥可见模型目录/);
  }
});
