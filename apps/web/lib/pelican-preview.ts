import { extractPelicanHtml } from "./pelican-html";

export interface PelicanArtworkSize {
  width: number;
  height: number;
}
export type PelicanPreviewMode = "fit" | "actual";

const DEFAULT_VIEWPORT: PelicanArtworkSize = { width: 1024, height: 768 };
const MAX_DIMENSION = 8192;
const MAX_PREPARED_CACHE = 64;

const preparedCache = new Map<string, { extractedHtml: string; viewport: PelicanArtworkSize }>();

function getPreparedBase(rawHtml: string): { extractedHtml: string; viewport: PelicanArtworkSize } | null {
  const cached = preparedCache.get(rawHtml);
  if (cached) {
    preparedCache.delete(rawHtml);
    preparedCache.set(rawHtml, cached);
    return cached;
  }
  const extractedHtml = extractPelicanHtml(rawHtml);
  if (!extractedHtml) return null;
  const entry = { extractedHtml, viewport: getPelicanViewport(extractedHtml) };
  preparedCache.set(rawHtml, entry);
  if (preparedCache.size > MAX_PREPARED_CACHE) {
    const oldest = preparedCache.keys().next().value;
    if (oldest !== undefined) preparedCache.delete(oldest);
  }
  return entry;
}

function validDimension(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value) && value > 0 && value <= MAX_DIMENSION;
}

export function getPelicanViewport(html: string): PelicanArtworkSize {
  if (typeof DOMParser === "undefined") return { ...DEFAULT_VIEWPORT };
  const doc = new DOMParser().parseFromString(html, "text/html");
  const content = Array.from(doc.body.children).filter((node) => !["SCRIPT", "STYLE", "LINK", "META"].includes(node.tagName));
  const svg = content.length === 1 && content[0].tagName.toLowerCase() === "svg" ? content[0] : null;
  if (!svg || Array.from(doc.body.childNodes).some((node) => node.nodeType === 3 && node.textContent?.trim())) {
    return { ...DEFAULT_VIEWPORT };
  }
  const pixelDimension = (value: string | null) => (value && /^\s*\d+(?:\.\d+)?(?:px)?\s*$/i.test(value) ? parseFloat(value) : NaN);
  const viewBox = svg.getAttribute("viewBox")?.trim().split(/[\s,]+/).map(Number);
  const boxWidth = viewBox?.length === 4 ? viewBox[2] : NaN;
  const boxHeight = viewBox?.length === 4 ? viewBox[3] : NaN;
  let width = pixelDimension(svg.getAttribute("width"));
  let height = pixelDimension(svg.getAttribute("height"));
  if (validDimension(boxWidth) && validDimension(boxHeight)) {
    if (validDimension(width) && !validDimension(height)) height = (width * boxHeight) / boxWidth;
    else if (validDimension(height) && !validDimension(width)) width = (height * boxWidth) / boxHeight;
    else if (!validDimension(width) && !validDimension(height)) {
      width = boxWidth;
      height = boxHeight;
    }
  }
  return validDimension(width) && validDimension(height) ? { width, height } : { ...DEFAULT_VIEWPORT };
}

export function fitPelicanArtwork(artwork: PelicanArtworkSize, available: PelicanArtworkSize, mode: PelicanPreviewMode) {
  const scale = mode === "actual" ? 1 : Math.max(0, Math.min(1, available.width / artwork.width, available.height / artwork.height));
  return { scale, width: artwork.width * scale, height: artwork.height * scale };
}

// The sandbox's layout viewport must not grow with its reported bounds.
// In particular, a fixed element at top: 43px and height: 100% would add
// another 43px on each resize. Undo only the sandbox's visual fit here.
export function pelicanFrameLayout(
  viewport: PelicanArtworkSize, artwork: PelicanArtworkSize, available: PelicanArtworkSize, mode: PelicanPreviewMode,
) {
  const fitted = fitPelicanArtwork(artwork, available, mode);
  const inside = fitPelicanArtwork(artwork, viewport, "fit");
  return { ...fitted, frameWidth: viewport.width, frameHeight: viewport.height, frameScale: fitted.scale / inside.scale };
}

export function createPelicanPreviewChannel(): string {
  const bytes = new Uint8Array(16);
  if (typeof crypto !== "undefined" && crypto.getRandomValues) {
    crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < bytes.length; i++) bytes[i] = Math.floor(Math.random() * 256);
  }
  return `pelican-${Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("")}`;
}

export function readPelicanSizeMessage(event: MessageEvent, source: Window | null, channel: string): PelicanArtworkSize | null {
  if (!source || event.source !== source || !event.data || typeof event.data !== "object") return null;
  const data = event.data as Record<string, unknown>;
  if (data.type !== "pelican-preview:size" || data.channel !== channel || !validDimension(data.width) || !validDimension(data.height)) {
    return null;
  }
  return { width: Math.ceil(data.width), height: Math.ceil(data.height) };
}

// Serialized into srcdoc: must remain completely self-contained.
export function installPelicanMeasurement(
  target: Window & typeof globalThis,
  channel: string,
  viewport: PelicanArtworkSize,
  limit: number,
  pauseWhenIdle = false,
) {
  const doc = target.document;
  let disposed = false;
  let timer = 0;
  let measures = 0;
  let sent = 0;
  let lastWidth = 0;
  let lastHeight = 0;
  let restorePresentation: (() => void) | undefined;
  let resizeObserver: ResizeObserver | undefined;
  let mutationObserver: MutationObserver | undefined;
  const timers: number[] = [];
  const observed = new WeakSet<Element>();
  const MAX_MEASURES = 24;
  const MAX_ELEMENTS = 2000;
  const MAX_PAUSED_RAFS = 8;
  let paused = false;
  let initialSettled = false;
  let externalPlaying: boolean | null = null;
  const nativeRaf = typeof target.requestAnimationFrame === "function" ? target.requestAnimationFrame.bind(target) : null;
  const nativeCancelRaf = typeof target.cancelAnimationFrame === "function" ? target.cancelAnimationFrame.bind(target) : null;
  const pendingRafs = new Map<number, FrameRequestCallback>();
  const resumedRafIds = new Map<number, number>();
  let nextPausedRafId = 1_000_000;

  function setPaused(nextPaused: boolean) {
    if (disposed || paused === nextPaused) return;
    paused = nextPaused;
    const root = doc.documentElement;
    if (root) {
      if (paused && typeof root.setAttribute === "function") root.setAttribute("data-pelican-paused", "true");
      else if (!paused && typeof root.removeAttribute === "function") root.removeAttribute("data-pelican-paused");
    }
    if (typeof doc.querySelectorAll === "function") {
      try {
        for (const svg of Array.from(doc.querySelectorAll("svg"))) {
          const anim = svg as SVGSVGElement;
          if (paused) anim.pauseAnimations?.();
          else anim.unpauseAnimations?.();
        }
      } catch { /* ignore SVG SMIL errors */ }
    }
    if (!paused && nativeRaf && pendingRafs.size > 0) {
      const entries = Array.from(pendingRafs.entries());
      pendingRafs.clear();
      for (const [virtualId, callback] of entries) {
        const nativeId = nativeRaf((timestamp) => {
          resumedRafIds.delete(virtualId);
          callback(timestamp);
        });
        resumedRafIds.set(virtualId, nativeId);
      }
    }
  }

  if (pauseWhenIdle && nativeRaf) {
    target.requestAnimationFrame = ((callback: FrameRequestCallback) => {
      if (disposed) return 0;
      if (!paused) return nativeRaf(callback);
      if (pendingRafs.size >= MAX_PAUSED_RAFS) {
        const oldest = pendingRafs.keys().next().value;
        if (oldest !== undefined) pendingRafs.delete(oldest);
      }
      const id = ++nextPausedRafId;
      pendingRafs.set(id, callback);
      return id;
    }) as typeof target.requestAnimationFrame;
    if (nativeCancelRaf) {
      target.cancelAnimationFrame = ((id: number) => {
        if (pendingRafs.delete(id)) return;
        const mapped = resumedRafIds.get(id);
        if (mapped !== undefined) {
          resumedRafIds.delete(id);
          nativeCancelRaf(mapped);
          return;
        }
        nativeCancelRaf(id);
      }) as typeof target.cancelAnimationFrame;
    }
  }

  function onControlMessage(event: MessageEvent) {
    if (disposed || event.source !== target.parent || !event.data || typeof event.data !== "object") return;
    const data = event.data as Record<string, unknown>;
    if (data.type !== "pelican-preview:play" || data.channel !== channel || typeof data.playing !== "boolean") return;
    externalPlaying = data.playing;
    if (data.playing) setPaused(false);
    else if (initialSettled) setPaused(true);
  }

  function pinDeclaration(style: CSSStyleDeclaration) {
    for (let i = 0; i < style.length; i++) {
      const property = style[i];
      const value = style.getPropertyValue(property);
      const pinned = value.replace(
        /("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|url\([^)]*\))|(-?\d*\.?\d+)([sld]?v[wh]|vmin|vmax)\b/gi,
        (match, literal: string | undefined, amount: string, unit: string) => {
          if (literal) return match;
          const lower = unit.toLowerCase();
          const base = lower === "vmin" ? Math.min(viewport.width, viewport.height)
            : lower === "vmax" ? Math.max(viewport.width, viewport.height)
              : lower.endsWith("w") ? viewport.width : viewport.height;
          return `${(Number(amount) * base) / 100}px`;
        },
      );
      if (pinned !== value) style.setProperty(property, pinned, style.getPropertyPriority(property));
    }
  }

  function pinRules(rules: CSSRuleList) {
    for (const rule of Array.from(rules)) {
      if ("style" in rule) pinDeclaration((rule as CSSStyleRule).style);
      if ("cssRules" in rule) pinRules((rule as CSSGroupingRule).cssRules);
    }
  }

  function collectElements(): Element[] {
    const out: Element[] = [doc.documentElement, doc.body];
    if (!doc.createTreeWalker || !target.NodeFilter) return out;
    const walker = doc.createTreeWalker(doc.body, target.NodeFilter.SHOW_ELEMENT, {
      acceptNode(node: Node) {
        const el = node as Element;
        const tag = el.tagName.toUpperCase();
        if (tag === "SCRIPT" || tag === "STYLE" || tag === "LINK" || tag === "META") {
          return target.NodeFilter.FILTER_REJECT;
        }
        // Skip descendants inside an SVG (its own bounding rect defines the canvas).
        if (el.parentElement && el.parentElement.closest("svg")) {
          return target.NodeFilter.FILTER_REJECT;
        }
        return target.NodeFilter.FILTER_ACCEPT;
      },
    });
    let current = walker.nextNode();
    while (current && out.length < MAX_ELEMENTS) {
      out.push(current as Element);
      current = walker.nextNode();
    }
    return out;
  }

  function prepareElements() {
    for (const sheet of Array.from(doc.styleSheets)) {
      try { pinRules(sheet.cssRules); } catch { /* ignore CSP-restricted sheets */ }
    }
    const elements = collectElements();
    for (const element of elements) {
      const styled = element as HTMLElement | SVGElement;
      if (styled.style) pinDeclaration(styled.style);
      if (resizeObserver && !observed.has(element)) {
        resizeObserver.observe(element);
        observed.add(element);
      }
    }
    return elements;
  }

  function measure() {
    timer = 0;
    if (disposed || !doc.body || measures >= MAX_MEASURES || sent >= 60) return;
    measures++;
    // Always measure in the document's original coordinate space. These
    // synchronous style changes finish before the next paint. Never infer
    // natural sizes by dividing rounded, already scaled rectangles.
    restorePresentation?.();
    restorePresentation = undefined;
    const elements = prepareElements();
    const root = doc.documentElement;
    const zoom = target.getComputedStyle(root).getPropertyValue("zoom");
    const parsed = parseFloat(zoom);
    const authorZoom = Number.isFinite(parsed) && parsed > 0 ? parsed / (zoom.endsWith("%") ? 100 : 1) : 1;
    let width = Math.max(viewport.width, doc.body.scrollWidth * authorZoom);
    let height = Math.max(viewport.height, doc.body.scrollHeight * authorZoom);
    let left = 0;
    let top = 0;
    for (const element of elements) {
      const rect = element.getBoundingClientRect();
      left = Math.min(left, rect.left + target.scrollX);
      top = Math.min(top, rect.top + target.scrollY);
      width = Math.max(width, rect.right + target.scrollX);
      height = Math.max(height, rect.bottom + target.scrollY);
    }
    const offsetX = Math.min(limit, Math.max(0, Math.ceil(-left)));
    const offsetY = Math.min(limit, Math.max(0, Math.ceil(-top)));
    width = Math.min(limit, Math.ceil(width + offsetX));
    height = Math.min(limit, Math.ceil(height + offsetY));
    const fit = Math.min(1, viewport.width / width, viewport.height / height);
    if (fit < 1 || offsetX || offsetY) {
      const style = root.style;
      // Zoom is applied for presentation only. Leave transform/scale animations
      // and fixed-position containing blocks alone, including on short pages.
      const properties = ["zoom"];
      if (offsetX || offsetY) properties.push("translate");
      const saved = properties.map(key => [key, style.getPropertyValue(key), style.getPropertyPriority(key)]);
      if (offsetX || offsetY) {
        const translate = target.getComputedStyle(root).translate;
        const [tx = "0px", ty = "0px", tz = ""] = !translate || translate === "none"
          ? [] : translate.split(/\s+(?![^()]*\))/);
        style.setProperty("translate", `calc(${tx} + ${offsetX / authorZoom}px) calc(${ty} + ${offsetY / authorZoom}px) ${tz}`, "important");
      }
      style.setProperty("zoom", String(authorZoom * fit), "important");
      const applied = saved.map(([key]) => style.getPropertyValue(key));
      restorePresentation = () => {
        saved.forEach(([key, value, priority], i) => {
          if (style.getPropertyValue(key) !== applied[i] || style.getPropertyPriority(key) !== "important") return;
          if (value) style.setProperty(key, value, priority);
          else style.removeProperty(key);
        });
      };
    }
    if (width === lastWidth && height === lastHeight) return;
    lastWidth = width;
    lastHeight = height;
    // Only publish changes in natural size, independent of the visual fit.
    sent++;
    target.parent.postMessage({ type: "pelican-preview:size", channel, width, height }, "*");
  }

  function schedule() {
    if (!disposed && !timer && measures < MAX_MEASURES && sent < 60) timer = target.setTimeout(measure, 80);
  }

  function start() {
    if (disposed || !doc.body) return;
    prepareElements();
    const root = doc.documentElement;
    const rootStyle = target.getComputedStyle(root);
    const pixelSize = (value: string, fallback: number) => (/^\d+(?:\.\d+)?px$/.test(value) && parseFloat(value) > 0 ? Math.min(limit, parseFloat(value)) : fallback);
    const width = pixelSize(rootStyle.width, viewport.width);
    const height = pixelSize(rootStyle.height, viewport.height);
    root.style.setProperty("width", `${width}px`, "important");
    root.style.setProperty("height", `${height}px`, "important");
    if (target.ResizeObserver) resizeObserver = new target.ResizeObserver(schedule);
    if (target.MutationObserver) {
      mutationObserver = new target.MutationObserver(schedule);
      // Only watch childList mutations (not per-frame SVG attribute changes) and disconnect once settled.
      mutationObserver.observe(doc.documentElement, { childList: true, subtree: true });
      timers.push(target.setTimeout(() => mutationObserver?.disconnect(), 3000));
    }
    doc.addEventListener("load", schedule, true);
    doc.fonts?.ready.then(schedule).catch(() => {});
    measure();
    const delays = pauseWhenIdle ? [100, 420] : [100, 500, 1500];
    for (const delay of delays) timers.push(target.setTimeout(schedule, delay));
    if (pauseWhenIdle) {
      timers.push(target.setTimeout(() => {
        initialSettled = true;
        if (!disposed && externalPlaying !== true) setPaused(true);
      }, 520));
    }
  }

  function stop() {
    disposed = true;
    target.clearTimeout(timer);
    timers.forEach((id) => target.clearTimeout(id));
    pendingRafs.clear();
    resumedRafIds.clear();
    resizeObserver?.disconnect();
    mutationObserver?.disconnect();
    doc.removeEventListener("load", schedule, true);
    doc.removeEventListener("DOMContentLoaded", start);
    if (pauseWhenIdle) target.removeEventListener("message", onControlMessage);
    target.removeEventListener("pagehide", stop);
  }

  if (pauseWhenIdle) target.addEventListener("message", onControlMessage);
  target.addEventListener("pagehide", stop, { once: true });
  if (doc.readyState === "loading") doc.addEventListener("DOMContentLoaded", start, { once: true });
  else start();
  return stop;
}

const PAUSE_STYLE = `<style data-pelican-pause-style>html[data-pelican-paused="true"] *,html[data-pelican-paused="true"] *::before,html[data-pelican-paused="true"] *::after{animation-play-state:paused!important;transition:none!important}</style>`;

export function createPelicanPreviewDocument(
  rawHtml: string,
  channel: string,
  options?: { pauseWhenIdle?: boolean },
): { srcdoc: string; viewport: PelicanArtworkSize } {
  const base = getPreparedBase(rawHtml);
  if (!base) return { srcdoc: "", viewport: { ...DEFAULT_VIEWPORT } };
  const { extractedHtml, viewport } = base;
  const pauseWhenIdle = Boolean(options?.pauseWhenIdle);
  const safeChannel = channel.replace(/[^a-zA-Z0-9_-]/g, "");
  const pauseTag = pauseWhenIdle ? PAUSE_STYLE : "";
  const script = `<script data-pelican-preview="${safeChannel}">(${installPelicanMeasurement.toString()})(window,${JSON.stringify(safeChannel)},${JSON.stringify(viewport)},${MAX_DIMENSION},${pauseWhenIdle ? "true" : "false"});<\/script>`;
  const endOfCsp = extractedHtml.indexOf(">", extractedHtml.indexOf("<meta")) + 1;
  return {
    srcdoc: extractedHtml.slice(0, endOfCsp) + pauseTag + script + extractedHtml.slice(endOfCsp),
    viewport,
  };
}
