import assert from "node:assert/strict";
import test from "node:test";
import { extractPelicanHtml, PELICAN_CSP } from "../lib/pelican-html.ts";
import { createPelicanPreviewDocument, fitPelicanArtwork, installPelicanMeasurement, pelicanFrameLayout, readPelicanSizeMessage } from "../lib/pelican-preview.ts";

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

test("repeated observations of a tall page never shrink the drawing or inflate the measured canvas", () => {
  // A 1024 × 811 HTML document in the initial 1024 × 768 frame. Some browser
  // layouts report the unscaled DOM rect even after CSS zoom is applied.
  const messages = [];
  const callbacks = new Map();
  let id = 0;
  let resize;
  let height = 811;
  const viewport = { width: 1024, height: 768 };
  let frame = { ...viewport };
  const listeners = { addEventListener() {}, removeEventListener() {} };
  const style = {
    length: 0,
    getPropertyValue(key) { return this[key] || ""; },
    setProperty(key, value) { this[key] = value; },
    getPropertyPriority(key) { return this[key] ? "important" : ""; },
    removeProperty(key) { delete this[key]; },
  };
  const root = {
    style,
    getBoundingClientRect: () => ({ left: 0, top: 0, right: 1024, bottom: 768 }),
  };
  const body = {
    scrollWidth: 1024,
    get scrollHeight() { return height; },
    getBoundingClientRect: () => {
      assert.ok(!style.zoom || style.zoom === "2", "measure without the host's temporary zoom");
      // A 100%-high fixed child with a 43px offset depends on the host's
      // actual frame height. Feeding the bounds back into layout would grow it.
      return { left: 0, top: 0, right: frame.width, bottom: Math.max(height, frame.height + 43) };
    },
  };
  const target = {
    ...listeners,
    document: { ...listeners, readyState: "complete", documentElement: root, body, styleSheets: [] },
    getComputedStyle: () => style,
    parent: { postMessage: message => {
      messages.push(message);
      const fit = pelicanFrameLayout(viewport, message, { width: 164, height: 123 }, "fit");
      frame = { width: fit.frameWidth, height: fit.frameHeight };
      assert.ok(Math.abs(fit.height - 123) < 1e-6);
      assert.deepEqual(frame, viewport);
    } },
    scrollX: 0, scrollY: 0,
    ResizeObserver: class {
      constructor(callback) { resize = callback; }
      observe() {}
      disconnect() {}
    },
    setTimeout(callback) { callbacks.set(++id, callback); return id; },
    clearTimeout(key) { callbacks.delete(key); },
  };
  const stop = installPelicanMeasurement(target, "test", { width: 1024, height: 768 }, 8192);
  function tick() {
    resize();
    for (const [key, callback] of [...callbacks]) {
      callbacks.delete(key);
      callback();
    }
  }
  for (let i = 0; i < 12; i++) tick();
  assert.deepEqual(messages, [{ type: "pelican-preview:size", channel: "test", width: 1024, height: 811 }]);
  assert.ok(Math.abs(Number(style.zoom) - 768 / 811) < 1e-6);
  assert.equal(style["will-change"], undefined);
  style.transform = "translateX(20px)";
  style.scale = "0.9";
  height = 846; // Content arriving after the first paint must still be included.
  for (let i = 0; i < 4; i++) tick();
  assert.deepEqual(messages.map(x => x.height), [811, 846]);
  assert.ok(Math.abs(Number(style.zoom) - 768 / 846) < 1e-6);
  assert.equal(style.scale, "0.9");
  assert.equal(style.transform, "translateX(20px)");
  assert.equal(style["transition-property"], undefined);
  // A transient overlay can protrude above the document. Removing it must
  // remove its offset as well, without suppressing a later author zoom change.
  const originalRect = body.getBoundingClientRect;
  body.getBoundingClientRect = () => ({ ...originalRect(), top: -100 });
  tick();
  assert.ok(style.translate.includes("100px"));
  body.getBoundingClientRect = originalRect;
  height = 811;
  tick();
  assert.equal(style.translate, undefined);
  assert.equal(messages.at(-1).height, 811);
  style.zoom = "2";
  tick();
  assert.equal(messages.at(-1).height, 1622);
  assert.ok(Math.abs(Number(style.zoom) - 2 * 768 / 1622) < 1e-6);
  stop();
  assert.equal(callbacks.size, 0);
});

test("switching fit and actual size keeps the layout viewport fixed", () => {
  const viewport = { width: 1024, height: 768 };
  const measured = { width: 1024, height: 811 };
  const available = { width: 298, height: 440 };
  for (const mode of ["fit", "actual", "fit"]) {
    const result = pelicanFrameLayout(viewport, measured, available, mode);
    assert.equal(result.frameWidth, 1024);
    assert.equal(result.frameHeight, 768);
    assert.equal(result.width, mode === "fit" ? 298 : 1024);
    assert.ok(Math.abs(result.frameScale * (768 / 811) - result.scale) < 0.00001);
  }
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
