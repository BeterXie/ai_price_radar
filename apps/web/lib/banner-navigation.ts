/** Runs in <head> before the incoming document's first paint. Native links still
 * navigate when transitions, storage, or JavaScript are unavailable. */
export const bannerNavigationScript = String.raw`(() => {
  const key = "pricememo:banner-navigation";
  const root = document.documentElement;
  const modes = ["radial", "expand", "fade"];
  const properties = ["x", "y", "radius", "top", "right", "bottom", "left"];
  let pending = null;
  const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
  const remove = () => { try { sessionStorage.removeItem(key); } catch {} };
  const reset = () => {
    delete root.dataset.bannerTransition;
    properties.forEach(name => root.style.removeProperty("--banner-nav-" + name));
  };
  const read = () => {
    try {
      const value = JSON.parse(sessionStorage.getItem(key) || "null");
      return value && modes.includes(value.mode) && Date.now() - value.at >= 0 && Date.now() - value.at < 10000
        && [value.x, value.y, value.top, value.right, value.bottom, value.left].every(n => Number.isFinite(n) && n >= 0 && n <= 1)
        ? value : null;
    } catch { return null; }
  };
  const apply = value => {
    const x = value.x * innerWidth, y = value.y * innerHeight;
    const radius = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
    root.dataset.bannerTransition = value.mode;
    root.style.setProperty("--banner-nav-x", x + "px");
    root.style.setProperty("--banner-nav-y", y + "px");
    root.style.setProperty("--banner-nav-radius", Math.ceil(radius) + "px");
    ["top", "right", "bottom", "left"].forEach(name => root.style.setProperty("--banner-nav-" + name, value[name] * 100 + "%"));
  };
  document.addEventListener("click", event => {
    pending = null;
    remove();
    const link = event.target instanceof Element && event.target.closest("a[data-banner-navigation]");
    if (!link || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey
      || link.target === "_blank" || link.hasAttribute("download") || reduced() || !("onpagereveal" in window) || !("onpageswap" in window)) return;
    const mode = link.dataset.bannerNavigation;
    const to = new URL(link.href, location.href);
    if (!modes.includes(mode) || to.origin !== location.origin || (to.pathname === location.pathname && to.search === location.search)) return;
    const rect = link.closest(".home-banner")?.getBoundingClientRect();
    if (!rect || !rect.width || !rect.height) return;
    const clamp = n => Math.min(1, Math.max(0, n));
    pending = { mode, from: location.href, to: to.href, at: Date.now(),
      x: clamp((rect.left + rect.width / 2) / innerWidth), y: clamp((rect.top + rect.height / 2) / innerHeight),
      top: clamp(rect.top / innerHeight), right: clamp(1 - rect.right / innerWidth),
      bottom: clamp(1 - rect.bottom / innerHeight), left: clamp(rect.left / innerWidth) };
    try { sessionStorage.setItem(key, JSON.stringify(pending)); } catch { pending = null; }
  });
  window.addEventListener("pageswap", event => {
    const value = read();
    if (!event.viewTransition) { remove(); return; }
    if (!pending || !value || reduced() || value.from !== location.href || event.activation?.entry.url !== value.to
      || event.activation?.navigationType === "traverse") {
      remove(); event.viewTransition.skipTransition(); return;
    }
    apply(value);
    event.viewTransition.finished.then(reset, reset);
    event.viewTransition.ready.catch(() => {});
    pending = null;
  });
  window.addEventListener("pagereveal", event => {
    const value = read();
    remove();
    reset();
    if (!event.viewTransition) return;
    if (!value || reduced() || value.to !== location.href || window.navigation?.activation?.navigationType === "traverse") {
      event.viewTransition.skipTransition(); return;
    }
    apply(value);
    event.viewTransition.finished.then(reset, reset);
    event.viewTransition.ready.catch(() => {});
  });
})();`;
