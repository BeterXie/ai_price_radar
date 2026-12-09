import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { computeScrollEdgeState } from "../lib/scroll-rail.ts";
import { SponsorLogo } from "../components/sponsor-logo.tsx";

test("computeScrollEdgeState reports no fades when content fits", () => {
  assert.deepEqual(computeScrollEdgeState(0, 390, 390), { fadeLeft: false, fadeRight: false });
  assert.deepEqual(computeScrollEdgeState(0, 390, 391), { fadeLeft: false, fadeRight: false });
  assert.deepEqual(computeScrollEdgeState(0, 0, 500), { fadeLeft: false, fadeRight: false });
});

test("computeScrollEdgeState toggles left and right edge masks across scroll positions", () => {
  assert.deepEqual(computeScrollEdgeState(0, 300, 600), { fadeLeft: false, fadeRight: true });
  assert.deepEqual(computeScrollEdgeState(120, 300, 600), { fadeLeft: true, fadeRight: true });
  assert.deepEqual(computeScrollEdgeState(300, 300, 600), { fadeLeft: true, fadeRight: false });
  assert.deepEqual(computeScrollEdgeState(299, 300, 600), { fadeLeft: true, fadeRight: false });
});

test("SponsorLogo renders fallback initial when src is missing and eager img when present", () => {
  const fallbackHtml = renderToStaticMarkup(createElement(SponsorLogo, { src: "", name: "LLMPort" }));
  assert.match(fallbackHtml, />L</);
  const imgHtml = renderToStaticMarkup(createElement(SponsorLogo, { src: "/sponsors/llmport.png", name: "LLMPort" }));
  assert.match(imgHtml, /src="\/sponsors\/llmport\.png"/);
  assert.doesNotMatch(imgHtml, /loading="lazy"/);
});
