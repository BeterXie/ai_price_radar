import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { FeatureNoticeContent } from "../components/feature-notice-content.tsx";
import { featureNoticeStorageKey } from "../lib/feature-notice.ts";

const notice = { enabled: true, badge: "网站动态", title: "新的 AI 服务入口", content: "<script>不会执行</script>",
  highlights: [{ title: "按需接入", content: "对比计费方式" }],
  actions: [{ label: "查看服务", url: "/relays" }, { label: "官网", url: "https://example.com" }] };

test("configurable notice renders content safely and preserves internal/external link behavior", () => {
  const html = renderToStaticMarkup(createElement(FeatureNoticeContent, { notice }));
  assert.match(html, /新的 AI 服务入口/);
  assert.match(html, /&lt;script&gt;不会执行&lt;\/script&gt;/);
  assert.match(html, /href="\/relays"/);
  assert.match(html, /href="https:\/\/example.com\/" target="_blank" rel="noopener noreferrer"/);
  assert.doesNotMatch(html, /同一个提示词|浏览开源技能/);
  const invalid = renderToStaticMarkup(createElement(FeatureNoticeContent, { notice: { ...notice, actions: [{ label: "坏链接", url: "javascript:alert(1)" }] } }));
  assert.doesNotMatch(invalid, /href=|坏链接/);
});

test("editor preview cannot navigate and old dismissal identity stays usable", () => {
  const html = renderToStaticMarkup(createElement(FeatureNoticeContent, { notice, preview: true }));
  assert.doesNotMatch(html, /href=|关闭提示|关闭更新提示/);
  assert.match(html, /查看服务/);
  assert.equal(featureNoticeStorageKey("skills_benchmark_v3753"), "apr:feature_notice:skills_benchmark_v3753");
  assert.notEqual(featureNoticeStorageKey("new-revision"), featureNoticeStorageKey("skills_benchmark_v3753"));
});
