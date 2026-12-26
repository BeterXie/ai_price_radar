import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createInterruptibleSpring } from "../lib/spring.ts";
import { LiquidGlassLayers } from "../components/motion/liquid-glass.tsx";
import { CopyWashButton } from "../components/motion/copy-wash-button.tsx";
import { SmoothAccordion } from "../components/motion/smooth-accordion.tsx";

const WEB_ROOT = path.resolve(import.meta.dirname, "..");

test("createInterruptibleSpring snaps immediately without rAF in SSR/reduced mode and cleans up", () => {
  const seen = [];
  const driver = createInterruptibleSpring(10, (value) => seen.push(value), { immediate: true });
  driver.setTarget(84.5);
  assert.deepEqual(seen, [84.5]);
  assert.equal(driver.getValue(), 84.5);
  driver.snap(12);
  assert.equal(driver.getValue(), 12);
  driver.destroy();
});

test("LiquidGlassLayers renders hydration-safe 4-layer markup without SSR svg or url() backdrop-filter", () => {
  const html = renderToStaticMarkup(createElement(LiquidGlassLayers, { variant: "compact", cornerRadius: 24 }));
  assert.match(html, /lg-layers/);
  assert.match(html, /lg-warp/);
  assert.match(html, /lg-scrim/);
  assert.match(html, /lg-rim--primary/);
  assert.match(html, /lg-rim--counter/);
  assert.match(html, /lg-rim--prism/);
  assert.doesNotMatch(html, /<svg/);
  const src = readFileSync(path.join(WEB_ROOT, "components", "motion", "liquid-glass.tsx"), "utf8");
  assert.doesNotMatch(src, /backdropFilter\s*:.*url\(/, "never append url(#...) to CSS backdrop-filter (drops blur in Chromium)");
});

test("dialog edge uses the shared backdrop without a second panel-sized blur", () => {
  const html = renderToStaticMarkup(createElement(LiquidGlassLayers, { variant: "dialog" }));
  assert.match(html, /lg-reflection/);
  assert.match(html, /lg-rim--primary/);
  assert.match(html, /aria-hidden="true"/);
  assert.doesNotMatch(html, /lg-warp|lg-scrim/);
});

test("the shop jump observes late image and price changes in the quote body, independent of decorative layers", () => {
  const source = readFileSync(path.join(WEB_ROOT, "components", "brand-quotes.tsx"), "utf8");
  assert.match(source, /<div ref=\{contentRef\} className="quote-dialog-inner"/);
  assert.match(source, /observer\?\.observe\(contentRef\.current\)/);
  assert.doesNotMatch(source, /observe\(panel\.firstElementChild\)/);
});

test("CopyWashButton and SmoothAccordion render accessible SSR contracts", () => {
  const copyHtml = renderToStaticMarkup(createElement(CopyWashButton, { text: "hello", label: "复制示例" }));
  assert.match(copyHtml, /class="copy-wash/);
  assert.match(copyHtml, /aria-live="polite"/);
  assert.match(copyHtml, /复制示例/);

  const accHtml = renderToStaticMarkup(
    createElement(SmoothAccordion, { summary: "问题标题" }, createElement("p", null, "详细回答")),
  );
  assert.match(accHtml, /aria-expanded="false"/);
  assert.match(accHtml, /bencho-accordion/);
  assert.match(accHtml, /inert/);
  assert.match(accHtml, /问题标题/);
  assert.match(accHtml, /详细回答/);
});

test("motion-glass.css enforces Chromium backdrop-root, layout, compositor and accessibility guardrails", () => {
  const css = readFileSync(path.join(WEB_ROOT, "app", "motion-glass.css"), "utf8");
  assert.doesNotMatch(css, /mix-blend-mode\s*:/i, "mix-blend-mode cancels Chromium backdrop-filter in positioned popovers");
  assert.doesNotMatch(css, /transition\s*:\s*all\b/i, "never use transition: all");
  assert.match(css, /\[data-sliding-ready="true"\]\s*>\s*:not\(\.sliding-thumb\):not\(\.lg-layers\)/, "must not pull .lg-layers into grid flow on .mobile-tab-bar");
  assert.match(css, /:where\([\s\S]*?\.icon-bloom:not\(\.floating-back-to-top\):not\(\.fixed\):not\(\.absolute\)/, ".icon-bloom default position must stay inside :where() at (0,0,0) specificity");
  assert.doesNotMatch(css, /^\)\s*:not\(/m, "never place :not() outside closing :where() (inflates specificity and breaks .ai-save { position: absolute })");
  assert.match(css, /\.directory-header\s*>\s*:not\(\.directory-header-bg\):not\(\.directory-mobile-menu\)/, "must keep .directory-mobile-menu static for landscape dropdown width");
  assert.match(css, /\.login-mode-tabs\s*>\s*\.sliding-thumb[\s\S]*?background:\s*var\(--panel\)/, "non-pricememo login mode sliding thumb must use var(--panel) for var(--ink) text contrast");
  assert.match(css, /\[data-brand="pricememo"\]\s+\.login-mode-tabs\s*>\s*\.sliding-thumb[\s\S]*?background:\s*var\(--ink\)/, "pricememo login mode sliding thumb must match directory.css var(--ink) bg / var(--panel) text");
  assert.match(css, /\.watchlist-feed\s*>\s*\.bencho-accordion\[data-open\][\s\S]*?display:\s*grid;/, "watchlist RSS accordion must override flex layout");
  assert.match(css, /\.trend-tooltip[\s\S]*?translate:\s*-50%\s+-100%/, "trend tooltip centering must use independent translate property");
  assert.match(css, /\.relay-pelican-float-dock[\s\S]*?translate:\s*-50%\s+0/, "Pelican float dock centering must use independent translate property");
  assert.match(css, /\.bencho-backdrop[\s\S]*?backdrop-filter:\s*none\s*!important/, "modal backdrops must drop blur under reduced transparency");
  assert.match(css, /\.bencho-backdrop\s*\{[^}]*backdrop-filter:\s*blur\(10px\)/, "shared modal backdrop diffuses the page once");
  assert.doesNotMatch(css, /\.watch-editor\[open\],\s*\[data-brand="pricememo"\]\s+dialog\.quote-dialog\[open\]\s*\{\s*position:\s*relative/, "glassy edge treatments must preserve native fixed-dialog positioning");
  assert.match(css, /\.site-notice\s+\.site-notice-trigger[\s\S]*?width:\s*auto;/, "SiteNotice SmoothAccordion trigger must override 44px button width");
  assert.match(css, /@media\s*\(prefers-reduced-transparency:\s*reduce\)/);
  assert.match(css, /@media\s*\(prefers-reduced-motion:\s*reduce\)/);
  assert.match(css, /--motion-ease:\s*cubic-bezier\(0\.22,\s*1,\s*0\.36,\s*1\)/);
  assert.match(css, /--motion-spring:\s*cubic-bezier\(0\.24,\s*1\.34,\s*0\.38,\s*1\)/);
  assert.match(css, /--motion-sheet:\s*cubic-bezier\(0\.32,\s*0\.72,\s*0,\s*1\)/);
  assert.match(css, /@property\s+--sweep/);
});
