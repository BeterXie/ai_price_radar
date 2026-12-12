import assert from "node:assert/strict";
import test from "node:test";
import { extractPelicanHtml, PELICAN_CSP } from "../lib/pelican-html.ts";
import { createPelicanPreviewDocument, fitPelicanArtwork, readPelicanSizeMessage } from "../lib/pelican-preview.ts";

test("extractPelicanHtml prepends strict no-network CSP, wraps bare SVG, and preserves doctype scripts", () => {
  const fromFence = extractPelicanHtml("```html\n<!doctype html><html><body><svg><circle/></svg></body></html>\n```");
  assert.ok(fromFence.startsWith(`<!doctype html>${PELICAN_CSP}`));
  assert.match(fromFence, /connect-src 'none'/);
  assert.match(fromFence, /<svg><circle\/><\/svg>/);

  const fromBareSvg = extractPelicanHtml("İ: <svg viewBox='0 0 400 300'><circle r='20'/></svg>\nDone.");
  assert.ok(fromBareSvg.startsWith(`<!doctype html>${PELICAN_CSP}`));
  assert.match(fromBareSvg, /<body><svg viewBox='0 0 400 300'><circle r='20'\/><\/svg><\/body>/);
  assert.doesNotMatch(fromBareSvg, /Done\./);

  const doctypeScript = extractPelicanHtml("<!doctype html><body><svg><circle/></svg><script>step()</script></body>");
  assert.match(doctypeScript, /<script>step\(\)<\/script>/);

  assert.equal(extractPelicanHtml("Just plain text without markup"), "");
});

test("createPelicanPreviewDocument injects measurement script once after a single CSP meta", () => {
  const { srcdoc } = createPelicanPreviewDocument("<svg viewBox='0 0 300 200'><rect/></svg>", "pelican-abc123");
  const cspMatches = srcdoc.match(/Content-Security-Policy/g) || [];
  assert.equal(cspMatches.length, 1);
  const cspPos = srcdoc.indexOf("Content-Security-Policy");
  const scriptPos = srcdoc.indexOf('data-pelican-preview="pelican-abc123"');
  assert.ok(cspPos > 0 && scriptPos > cspPos);
});

test("fitPelicanArtwork scales down in fit mode and keeps 1x in actual mode", () => {
  const fitted = fitPelicanArtwork({ width: 1024, height: 768 }, { width: 256, height: 192 }, "fit");
  assert.equal(fitted.scale, 0.25);
  assert.equal(fitted.width, 256);
  assert.equal(fitted.height, 192);

  const actual = fitPelicanArtwork({ width: 1024, height: 768 }, { width: 256, height: 192 }, "actual");
  assert.equal(actual.scale, 1);
  assert.equal(actual.width, 1024);
});

test("readPelicanSizeMessage validates source window, channel, and bounded dimensions", () => {
  const fakeWindow = {};
  assert.deepEqual(
    readPelicanSizeMessage({ source: fakeWindow, data: { type: "pelican-preview:size", channel: "ch1", width: 800.2, height: 600.1 } }, fakeWindow, "ch1"),
    { width: 801, height: 601 },
  );
  assert.equal(readPelicanSizeMessage({ source: {}, data: { type: "pelican-preview:size", channel: "ch1", width: 800, height: 600 } }, fakeWindow, "ch1"), null);
  assert.equal(readPelicanSizeMessage({ source: fakeWindow, data: { type: "pelican-preview:size", channel: "wrong", width: 800, height: 600 } }, fakeWindow, "ch1"), null);
  assert.equal(readPelicanSizeMessage({ source: fakeWindow, data: { type: "pelican-preview:size", channel: "ch1", width: 99999, height: 600 } }, fakeWindow, "ch1"), null);
});
