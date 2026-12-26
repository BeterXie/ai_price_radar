import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { RelayHealthPanel } from "../components/relay-health.tsx";
import { readFileSync } from "node:fs";
import path from "node:path";
import { galleryPageStart, RelayPelicanGallery } from "../components/relay-pelican-gallery.tsx";

test("health panel renders 5 core metrics without candy test and labels nonzero cache samples", () => {
  const health = {
    latency_ms: 1200,
    connect_latency_ms: 210,
    availability_7d: 99.5,
    sample_count_7d: 60,
    cache_hit_rate_24h: 94.92,
    cache_sample_count_24h: 3,
    cache_attempt_count_24h: 5,
    first_token_p50_ms: 450,
    first_token_sample_count_24h: 12,
  };
  const render = (value) => renderToStaticMarkup(createElement(RelayHealthPanel, { health: value, now: 0 }));
  const html = render(health);
  assert.doesNotMatch(html, /糖果/);
  assert.match(html, /响应总耗时/);
  assert.match(html, /站点 PING/);
  assert.match(html, /可用率 <span>· 7天<\/span>/);
  assert.match(html, /重复输入缓存率/);
  assert.match(html, /首字 P50/);
  assert.equal((html.match(/<dt>/g) || []).length, 5);
  assert.match(html, /缓存：3\/5 次非零样本 · 去极值后 1 次均值/);
  assert.match(html, /先排除零命中/);
  assert.match(html, /<dd>94\.92%<\/dd>/);
  assert.doesNotMatch(render({ ...health, cache_hit_rate_24h: null }), /<dd>0%<\/dd>/);
});

test("fast vertical scrolling commits offscreen previews after one idle notification", () => {
  const source = readFileSync(path.join(import.meta.dirname, "..", "components", "relay-pelican-gallery.tsx"), "utf8");
  assert.match(source, /cancelIdle = subscribeNextScrollIdle\(\(\) => \{[\s\S]*?cancelIdle\?\.\(\);\s*cancelIdle = undefined;/);
  assert.match(source, /function subscribeNextScrollIdle\([\s\S]*?cancelled = true;\s*const stop = unsubscribe;[\s\S]*?stop\(\);\s*onIdle\(\);/);
});

test("cache rate distinguishes insufficient samples from no data", () => {
  for (const count of [0, 1, 2]) {
    const html = renderToStaticMarkup(createElement(RelayHealthPanel, {
      health: { cache_hit_rate_24h: null, cache_sample_count_24h: count, cache_attempt_count_24h: count + 4 },
      now: 0,
    }));
    assert.match(html, /满 3 个非零样本后计算/);
    assert.match(html, count ? /<dd>样本不足<\/dd>/ : /<dd>暂无数据<\/dd>/);
    assert.doesNotMatch(html, /<dd>0%<\/dd>/);
  }
});

test("partial gallery pages return to the same group and stay within bounds", () => {
  const starts = [0];
  for (const direction of [1, 1, 1, -1, -1, -1]) starts.push(galleryPageStart(starts.at(-1), 3, 7, direction));
  assert.deepEqual(starts, [0, 3, 4, 4, 3, 0, 0]);
  assert.equal(galleryPageStart(0, 6, 2, 1), 0);
  assert.equal(galleryPageStart(6, 6, 12, -1), 0);
  for (const columns of [1, 2]) {
    let first = 0;
    for (let i = columns; i < 12; i += columns) {
      first = galleryPageStart(first, columns, 12, 1);
      assert.equal(first, i);
    }
    assert.equal(galleryPageStart(first, columns, 12, 1), first);
    assert.equal(galleryPageStart(first, columns, 12, -1), first - columns);
  }
});

test("pelican gallery renders waiting state, failure reason, and Asia/Shanghai timestamps", () => {
  const empty = renderToStaticMarkup(createElement(RelayPelicanGallery, {
    stationId: 1, stationName: "LLMPort", health: { pelican_artworks: [] }, now: Date.UTC(2026, 11, 12, 9, 0),
  }));
  assert.match(empty, /鹈鹕测智/);
  assert.match(empty, /等待首次采样/);

  const failed = renderToStaticMarkup(createElement(RelayPelicanGallery, {
    stationId: 1,
    stationName: "LLMPort",
    health: { pelican_artworks: [], pelican_latest_status: "invalid_response", pelican_latest_error: "max_tokens" },
    now: Date.UTC(2026, 11, 12, 9, 0),
  }));
  assert.match(failed, /输出触及上限/);

  const withArtworks = renderToStaticMarkup(createElement(RelayPelicanGallery, {
    stationId: 1,
    stationName: "LLMPort",
    health: {
      pelican_artworks: [
        { id: 101, checked_at: "2026-12-12T08:30:00Z", latency_ms: 14200, first_token_ms: 1200, probe_model: "gpt-6-astra" },
        { id: 100, checked_at: "2026-12-12T07:30:00Z", latency_ms: 9800, first_token_ms: 900, probe_model: "gpt-6-astra" },
      ],
    },
    now: Date.UTC(2026, 11, 12, 9, 0),
  }));
  assert.match(withArtworks, /近 7 天 2 张<span class="relay-pelican-long-label">实测画作<\/span>/);
  assert.match(withArtworks, /12-12 16:30/);
  assert.match(withArtworks, /14\.2 s/);
  assert.match(withArtworks, /放大查看 LLMPort/);
});
