import assert from "node:assert/strict";
import test from "node:test";
import vm from "node:vm";
import { bannerNavigationScript } from "../lib/banner-navigation.ts";

const key = "pricememo:banner-navigation";
function page(url = "https://example.com/", storage = new Map(), reduced = false, supported = true) {
  const listeners = new Map();
  const properties = new Map();
  const root = { dataset: {}, style: { setProperty: (k, v) => properties.set(k, v), removeProperty: k => properties.delete(k) } };
  class Element {
    constructor(mode = "radial", href = "/skills/video", target = "") { Object.assign(this, { dataset: { bannerNavigation: mode }, href, target }); }
    hasAttribute() { return false; }
    closest(selector) {
      return selector === ".home-banner" ? { getBoundingClientRect: () => ({ left: 100, right: 900, top: 100, bottom: 400, width: 800, height: 300 }) } : this;
    }
  }
  const document = { documentElement: root, addEventListener: (name, fn) => listeners.set(name, fn) };
  const window = { addEventListener: document.addEventListener, ...(supported ? { onpageswap: null, onpagereveal: null } : {}) };
  const sessionStorage = { getItem: k => storage.get(k) ?? null, setItem: (k, v) => storage.set(k, v), removeItem: k => storage.delete(k) };
  vm.runInNewContext(bannerNavigationScript, { document, window, sessionStorage, Element, URL, location: new URL(url), innerWidth: 1000, innerHeight: 800, matchMedia: () => ({ matches: reduced }) });
  const click = (mode = "radial", overrides = {}, href = "/skills/video", target = "") => listeners.get("click")({ target: new Element(mode, href, target), button: 0, ...overrides });
  const transition = () => {
    let finish;
    const result = { skipped: false, skipTransition() { this.skipped = true; }, ready: Promise.resolve(), finished: new Promise(resolve => { finish = resolve; }), finish: () => finish() };
    return result;
  };
  return { root, properties, click, transition, fire: (name, event) => listeners.get(name)(event), window, storage };
}

test("cross-document reveal starts at the banner center and consumes its navigation state", async () => {
  const outgoing = page();
  outgoing.click();
  const leave = outgoing.transition();
  outgoing.fire("pageswap", { viewTransition: leave, activation: { entry: { url: "https://example.com/skills/video" }, navigationType: "push" } });
  assert.equal(leave.skipped, false);
  const incoming = page("https://example.com/skills/video", outgoing.storage);
  const enter = incoming.transition();
  incoming.fire("pagereveal", { viewTransition: enter });
  assert.equal(enter.skipped, false);
  assert.equal(incoming.root.dataset.bannerTransition, "radial");
  assert.equal(incoming.properties.get("--banner-nav-x"), "500px");
  assert.equal(incoming.properties.get("--banner-nav-y"), "250px");
  assert.ok(parseFloat(incoming.properties.get("--banner-nav-radius")) >= Math.hypot(500, 550));
  assert.equal(outgoing.storage.size, 0);
  enter.finish();
  await Promise.resolve();
  assert.equal(incoming.root.dataset.bannerTransition, undefined);
  assert.equal(incoming.properties.size, 0);
});

test("configured effects preserve the banner rectangle, and repeated clicks use the latest target", () => {
  const p = page();
  p.click("expand");
  const value = JSON.parse(p.storage.get(key));
  assert.equal(value.top, .125);
  assert.equal(value.bottom, .5);
  p.click("fade", {}, "/skills/latest");
  assert.equal(JSON.parse(p.storage.get(key)).mode, "fade");
  assert.equal(JSON.parse(p.storage.get(key)).to, "https://example.com/skills/latest");
});

test("native link semantics and accessibility preferences bypass animation", () => {
  for (const override of [{ ctrlKey: true }, { metaKey: true }, { shiftKey: true }, { altKey: true }, { button: 1 }, { defaultPrevented: true }]) {
    const p = page(); p.click("radial", override); assert.equal(p.storage.size, 0);
  }
  for (const mode of ["direct", "new_tab", "unknown"]) { const p = page(); p.click(mode); assert.equal(p.storage.size, 0); }
  for (const [href, target] of [["https://external.example/", ""], ["/", ""], ["/#section", ""], ["/skills/video", "_blank"]]) {
    const p = page(); p.click("radial", {}, href, target); assert.equal(p.storage.size, 0);
  }
  for (const p of [page(undefined, undefined, true), page(undefined, undefined, false, false)]) { p.click(); assert.equal(p.storage.size, 0); }
});

test("stale, cancelled, mismatched, ordinary and history navigations never reuse an effect", () => {
  for (const kind of ["stale", "malformed", "mismatch", "history", "ordinary"]) {
    const source = page(); source.click();
    const value = JSON.parse(source.storage.get(key));
    if (kind === "stale") source.storage.set(key, JSON.stringify({ ...value, at: Date.now() - 20000 }));
    if (kind === "malformed") source.storage.set(key, "{");
    if (kind === "ordinary") source.storage.clear();
    const next = page(kind === "mismatch" ? "https://example.com/elsewhere" : value.to, source.storage);
    if (kind === "history") next.window.navigation = { activation: { navigationType: "traverse" } };
    const transition = next.transition();
    next.fire("pagereveal", { viewTransition: transition });
    assert.equal(transition.skipped, true, kind);
    assert.equal(next.storage.size, 0);
  }
  const p = page(); p.click();
  const cancelled = p.transition();
  p.fire("pageswap", { viewTransition: cancelled, activation: { entry: { url: "https://example.com/different" } } });
  assert.equal(cancelled.skipped, true);
  assert.equal(p.storage.size, 0);
});
