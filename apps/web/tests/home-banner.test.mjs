import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { HomeBanner } from "../components/home-banner.tsx";
import { getHomeBanners } from "../lib/api.ts";
import { DEFAULT_BANNER_MOTION, bannerStatus, bannerDraft, emptyBanner } from "../lib/home-banner.ts";
import { HomeBannerMotionEditor } from "../components/home-banner-motion-editor.tsx";
import { inventoryTime } from "../components/inventory-status.tsx";

const item = (id, values = {}) => ({ ...emptyBanner(), id, title: `精选内容 ${id}`, link_url: "/skills", ...values });
const render = (items, values = {}) => renderToStaticMarkup(createElement(HomeBanner, { data: { enabled: true, autoplay: true, items, ...values } }));

test("inventory dashboard reads unzoned database dates as UTC", () => {
  assert.match(inventoryTime("2026-12-30T08:00:00"), /16:00/);
  assert.equal(inventoryTime("2026-12-30T08:00:00Z"), inventoryTime("2026-12-30T16:00:00+08:00"));
  assert.equal(inventoryTime("invalid"), "暂无");
});

test("disabled or empty banners render nothing, including spacing and controls", () => {
  assert.equal(render([item(1)], { enabled: false }), "");
  assert.equal(render([]), "");
});

test("configured timing, height and disabled shrink apply at first paint", () => {
  const items = [item(1, { image_only: true, image_url: "/s.webp" }), item(2)];
  const motion = { ...DEFAULT_BANNER_MOTION, transition_ms: 0, shrink_duration_ms: 800, settled_height: "tall" };
  const html = render(items, { motion });
  assert.match(html, /data-height="tall"/);
  assert.match(html, /data-intro="expanded"/);
  assert.match(html, /--banner-fade:0ms/);
  assert.match(html, /--banner-shrink-time:800ms/);
  const fixed = render(items, { motion: { ...motion, shrink_enabled: false } });
  assert.match(fixed, /data-height="full"/);
  assert.match(fixed, /data-intro="settled"/);
});

test("motion preview runs the real intro without publishing sponsor links or tracking clicks", () => {
  const data = { enabled: true, autoplay: true, motion: DEFAULT_BANNER_MOTION, items: [
    item(1, { content_type: "sponsor", image_only: true, image_url: "/sg.webp", link_url: "https://example.com/join" }), item(2),
  ] };
  for (const preview of ["static", "playback"]) {
    const html = renderToStaticMarkup(createElement(HomeBanner, { data, preview }));
    assert.ok(html.includes(`data-intro="${preview === "static" ? "settled" : "expanded"}"`));
    assert.doesNotMatch(html, /home-banner-link|example.com/);
  }
});

test("motion editor enables trial playback only for eligible slides, independent of live autoplay", () => {
  const motion = { ...DEFAULT_BANNER_MOTION, interval_ms: 4500, shrink_delay_ms: 0 };
  const sponsor = { ...item(1, { content_type: "sponsor", sponsor_name: "SglblAPI", is_enabled: true }),
    content_available: true, click_count: 0, sort_order: 1 };
  const editor = (items, adsEnabled = true) => renderToStaticMarkup(createElement(HomeBannerMotionEditor, {
    data: { enabled: true, autoplay: false, motion: DEFAULT_BANNER_MOTION, items }, adsEnabled, motion, busy: false, dirty: true,
  }));
  const settings = editor([sponsor]);
  assert.match(settings, /每张 4.5 秒/);
  assert.match(settings, /0 秒后/);
  assert.match(settings, /首张停留后缩小/);
  const previewButton = html => html.match(/<button\b[^>]*>试播动效<\/button>/)?.[0];
  assert.ok(previewButton(settings));
  assert.doesNotMatch(previewButton(settings), /disabled/);
  assert.match(previewButton(editor([sponsor], false)), /disabled/);
  assert.match(previewButton(editor([{ ...sponsor, is_enabled: false }])), /disabled/);
  assert.match(previewButton(editor([])), /disabled/);
  assert.match(settings, /保存动效/);
});

test("SSR exposes the first slide and makes hidden slides inert", () => {
  const html = render([item(1), item(2), item(3), item(4, { title: "AI 服务", link_url: "/relays", image_only: true, image_url: "/banners/ai-services.webp" }), item(5)]);
  assert.equal((html.match(/aria-roledescription="幻灯片"/g) || []).length, 4);
  assert.equal((html.match(/aria-hidden="true" inert=""/g) || []).length, 3);
  assert.match(html, /data-active="true"/);
  assert.doesNotMatch(html, /home-banner-controls|aria-label="(?:播放轮播|暂停轮播|上一张精选|下一张精选)"/);
  assert.match(html, /aria-label="查看第 4 张：AI 服务"/);
  assert.match(html, /class="home-banner-link"[^>]*href="\/relays"/);
  assert.doesNotMatch(html, /精选内容 5|target="_blank"/);
});

test("single banners have no carousel controls and sponsorship is not inferred from a theme", () => {
  const html = render([item(1, { content_type: "sponsor", sponsor_name: "合作伙伴", link_url: "https://example.com", theme: "blue" })]);
  assert.match(html, /赞助 · 广告/);
  assert.match(html, /rel="noopener noreferrer sponsored nofollow"/);
  assert.doesNotMatch(html, /aria-label="播放轮播"|aria-label="下一张精选"/);
  const news = render([item(2, { content_type: "news", link_url: "https://example.com" })]);
  assert.doesNotMatch(news, /sponsored|赞助 · 广告/);
});

test("dot navigation has accessible titles without the removed small labels", () => {
  const html = render([item(1), item(2)]);
  assert.match(html, /aria-label="查看第 2 张：精选内容 2"/);
  assert.match(html, /class="home-banner-dots"/);
  assert.doesNotMatch(html, /home-banner-tab-(index|label|short)|>01</);
});

test("whole-banner links carry the configured effect and videos wait until visible", () => {
  const html = render([item(1, { video_url: "/movie.mp4", image_url: "/poster.webp", navigation_mode: "expand" })]);
  assert.match(html, /class="home-banner-link"[^>]*href="\/skills"[^>]*data-banner-navigation="expand"/);
  assert.match(html, /aria-label="播放视频预览"/);
  assert.match(html, /src="\/poster.webp"/);
  assert.doesNotMatch(html, /<video|src="\/movie.mp4"/);
  assert.match(render([item(2, { navigation_mode: "new_tab" })]), /target="_blank"/);
});

test("article slides reuse the configured cover on mobile, leaving media and sponsor layouts alone", () => {
  const article = { content_type: "news", link_url: "/skills/story", image_url: "/story.webp" };
  const html = render([item(1, article), item(2, { ...article, mobile_image_url: "/mobile.webp" })]);
  assert.match(html, /home-banner-slide"[^>]*data-article="true"/);
  assert.match(html, /home-banner-media" data-mobile="true"/);
  assert.match(html, /src="\/story.webp"/);
  assert.match(html, /srcSet="\/mobile.webp"/);
  assert.match(render([item(1, { link_url: "/skills/story" })]), /data-article="true"/);
  for (const override of [{ video_url: "/movie.mp4" }, { image_only: true }, { content_type: "sponsor" }]) {
    assert.doesNotMatch(render([item(1, { ...article, ...override })]), /data-article="true"/);
  }
});

test("image-only banners keep a useful title until their poster loads, with no video controls", () => {
  const html = render([item(1, { image_only: true, image_url: "/poster.webp", mobile_image_url: "/mobile.webp", video_url: "/movie.mp4" })]);
  assert.match(html, /data-has-media="true"/);
  assert.match(html, /src="\/poster.webp"/);
  assert.match(html, /srcSet="\/mobile.webp"/);
  assert.match(html, /home-banner-copy/);
  assert.match(html, /<h2>精选内容 1<\/h2>/);
  assert.match(html, /aria-busy="true"/);
  assert.doesNotMatch(html, /播放视频预览|<video|src="\/movie.mp4"/);
  assert.match(html, /aria-label="精选内容 1"/);
  const sponsor = render([item(2, { image_only: true, image_url: "/poster.webp", logo_url: "/sponsors/sglbl.svg", content_type: "sponsor", sponsor_name: "SglblAPI" })]);
  assert.match(sponsor, /赞助 · 广告/);
  assert.match(sponsor, /class="home-banner-logo" src="\/sponsors\/sglbl.svg" alt="SglblAPI Logo"/);
});

test("all carousel posters load before selection, only the first gets high priority, and titles are escaped", () => {
  const html = render([item(1, { image_url: "/first.png", title: "<script>bad</script>" }), item(2, { image_url: "/second.png" })]);
  assert.match(html, /src="\/first.png"/);
  assert.match(html, /src="\/second.png"/);
  assert.equal((html.match(/loading="eager"/g) || []).length, 2);
  assert.equal((html.match(/fetchPriority="high"/g) || []).length, 1);
  assert.match(html, /fetchPriority="low"/);
  assert.doesNotMatch(html, /<script>/);
  assert.match(html, /&lt;script&gt;/);
});

test("banner fetch uses fresh data and safely collapses on failure", async context => {
  const mockedFetch = context.mock.method(globalThis, "fetch", async () => {
    return new Response("unavailable", { status: 503 });
  });
  assert.deepEqual(await getHomeBanners(), { enabled: false, autoplay: false, motion: DEFAULT_BANNER_MOTION, items: [] });
  assert.equal(mockedFetch.mock.callCount(), 1);
  assert.equal(mockedFetch.mock.calls[0].arguments[1].cache, "no-store");
});

test("admin distinguishes master/ad switches, withdrawn content and expiry", () => {
  const row = { ...item(1, { content_type: "sponsor" }), is_enabled: true, content_available: true, sort_order: 0, click_count: 4 };
  assert.equal(bannerStatus(row, false, true), "待展示 · 总开关关闭");
  assert.equal(bannerStatus(row, true, false), "待展示 · 广告已关闭");
  assert.equal(bannerStatus({ ...row, content_type: "news" }, true, false), "展示中");
  assert.equal(bannerStatus({ ...row, content_available: false }, true, true), "关联内容已撤下");
  assert.equal(bannerStatus({ ...row, ends_at: "2020-01-01T00:00:00Z" }, true, true), "已过期");
  const draft = bannerDraft(row);
  assert.equal(draft.content_type, "sponsor");
  assert.ok(!("click_count" in draft) && !("id" in draft));
});
