"use client";

import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { CaretLeft, CaretRight, MagnifyingGlassPlus, X } from "@phosphor-icons/react/ssr";
import { PelicanArtworkPreview } from "@/components/pelican-artwork-preview";
import { LiquidGlassLayers } from "@/components/motion/liquid-glass";
import { SlidingThumb } from "@/components/motion/sliding-segments";
import { prefersReducedMotion } from "@/lib/spring";
import { promoApiPath } from "@/lib/brands";
import { exactTime, relativeTime } from "@/lib/format";
import { computeScrollEdgeState } from "@/lib/scroll-rail";
import { extractPelicanHtml } from "@/lib/pelican-html";
import type { PelicanPreviewMode } from "@/lib/pelican-preview";
import type { RelayHealth, RelayPelicanArtworkDetail, RelayPelicanArtworkSummary } from "@/lib/types";

type BodyState = {
  status: "loading" | "ready" | "invalid" | "error";
  rawHtml: string;
};

const MAX_CONCURRENT_LOADS = 4;
const MAX_CACHE_ENTRIES = 64;
const FETCH_TIMEOUT_MS = 15_000;
const publicApiBase = process.env.NEXT_PUBLIC_API_BASE_URL || "";

const bodyCache = new Map<string, BodyState>();
const listeners = new Map<string, Set<() => void>>();
const activeControllers = new Map<string, AbortController>();
const releaseTimers = new Map<string, ReturnType<typeof setTimeout>>();
const queue: { key: string; stationId: number; artworkId: number }[] = [];
let inFlight = 0;

const getServerSnapshot = (): BodyState | undefined => undefined;

function notify(key: string) {
  listeners.get(key)?.forEach((cb) => cb());
}

function touchCache(key: string, value: BodyState) {
  bodyCache.delete(key);
  bodyCache.set(key, value);
  if (bodyCache.size <= MAX_CACHE_ENTRIES) return;
  for (const candidate of bodyCache.keys()) {
    if (bodyCache.size <= MAX_CACHE_ENTRIES) break;
    if (candidate === key) continue;
    const hasSubs = (listeners.get(candidate)?.size ?? 0) > 0;
    const state = bodyCache.get(candidate);
    if (!hasSubs && state?.status !== "loading") {
      bodyCache.delete(candidate);
    }
  }
}

function pumpQueue() {
  while (inFlight < MAX_CONCURRENT_LOADS && queue.length > 0) {
    const next = queue.shift()!;
    if ((listeners.get(next.key)?.size ?? 0) === 0) {
      if (bodyCache.get(next.key)?.status === "loading") bodyCache.delete(next.key);
      continue;
    }
    inFlight += 1;
    const controller = new AbortController();
    activeControllers.set(next.key, controller);
    const timeoutId = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);

    fetch(`${publicApiBase}${promoApiPath(`/relays/${next.stationId}/pelican/${next.artworkId}`)}`, { signal: controller.signal })
      .then((res) => (res.ok ? res.json() : Promise.reject(new Error(`HTTP ${res.status}`))))
      .then((data: RelayPelicanArtworkDetail) => {
        const raw = data.response_html || "";
        // Validate once without double-wrapping: PelicanArtworkPreview wraps rawHtml once.
        const valid = Boolean(extractPelicanHtml(raw));
        touchCache(next.key, valid ? { status: "ready", rawHtml: raw } : { status: "invalid", rawHtml: "" });
      })
      .catch(() => {
        if (controller.signal.aborted && (listeners.get(next.key)?.size ?? 0) === 0) {
          bodyCache.delete(next.key);
        } else {
          touchCache(next.key, { status: "error", rawHtml: "" });
        }
      })
      .finally(() => {
        clearTimeout(timeoutId);
        activeControllers.delete(next.key);
        inFlight -= 1;
        notify(next.key);
        pumpQueue();
      });
  }
}

function requestArtworkBody(stationId: number, artworkId: number) {
  const key = `${stationId}:${artworkId}`;
  const existing = bodyCache.get(key);
  if (existing && existing.status !== "error") return;
  touchCache(key, { status: "loading", rawHtml: "" });
  notify(key);
  if (!queue.some((item) => item.key === key) && !activeControllers.has(key)) {
    queue.push({ key, stationId, artworkId });
  }
  pumpQueue();
}

function scheduleReleaseIfUnused(key: string) {
  if ((listeners.get(key)?.size ?? 0) > 0) return;
  if (releaseTimers.has(key)) return;
  // Brief grace window prevents React StrictMode unmount/remount cycles from aborting live fetches.
  const timer = setTimeout(() => {
    releaseTimers.delete(key);
    if ((listeners.get(key)?.size ?? 0) > 0) return;
    const queuedIdx = queue.findIndex((item) => item.key === key);
    if (queuedIdx >= 0) {
      queue.splice(queuedIdx, 1);
      if (bodyCache.get(key)?.status === "loading") bodyCache.delete(key);
    }
    const ctrl = activeControllers.get(key);
    if (ctrl) ctrl.abort();
  }, 150);
  releaseTimers.set(key, timer);
}

function useArtworkBody(stationId: number, artworkId: number | null, enabled: boolean): BodyState | undefined {
  const key = enabled && artworkId !== null ? `${stationId}:${artworkId}` : "";

  const subscribe = useCallback(
    (onStoreChange: () => void) => {
      if (!key) return () => {};
      const pendingRelease = releaseTimers.get(key);
      if (pendingRelease) {
        clearTimeout(pendingRelease);
        releaseTimers.delete(key);
      }
      let set = listeners.get(key);
      if (!set) {
        set = new Set();
        listeners.set(key, set);
      }
      set.add(onStoreChange);
      return () => {
        set?.delete(onStoreChange);
        if (set && set.size === 0) {
          listeners.delete(key);
          scheduleReleaseIfUnused(key);
        }
      };
    },
    [key],
  );

  const getSnapshot = useCallback(() => (key ? bodyCache.get(key) : undefined), [key]);
  const snapshot = useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);

  useEffect(() => {
    if (!enabled || artworkId === null) return;
    requestArtworkBody(stationId, artworkId);
  }, [enabled, stationId, artworkId]);

  return snapshot;
}

function durationLabel(ms: number): string {
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

const shortFormatter = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

function shortTimestamp(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const parts = Object.fromEntries(shortFormatter.formatToParts(d).map((p) => [p.type, p.value]));
  return `${parts.month}-${parts.day} ${parts.hour}:${parts.minute}`;
}

const errorLabels: Record<string, string> = {
  timeout: "采样超时",
  max_tokens: "输出触及上限",
  no_html: "未返回 HTML/SVG",
  empty_output: "模型空回复",
  too_large: "输出超过体积上限",
  invalid_encoding: "返回编码异常",
  credential_echo: "响应异常已拦截",
  stream_incomplete: "流式传输中断",
  rate_limited: "接口限流",
  credential_error: "密钥异常",
  config_error: "配置异常",
  connection_error: "连接失败",
};

// Shared viewport observer + scroll-idle staggered mount scheduler:
// - 1 IntersectionObserver for all 300+ thumbnail cards instead of 1 per card
// - Vertical-only buffer ("320px 0px") prevents mounting off-screen horizontal strip cards
// - Defers iframe mounting while actively scrolling and drains at most 2 per frame when idle
const SCROLL_IDLE_MS = 140;
const MOUNTS_PER_FRAME = 2;
const thumbCallbacks = new WeakMap<Element, (intersecting: boolean) => void>();
let sharedThumbObserver: IntersectionObserver | null = null;
let observedThumbCount = 0;

let pageScrolling = false;
let scrollIdleTimer: ReturnType<typeof setTimeout> | undefined;
const scrollIdleListeners = new Set<() => void>();
const pendingMounts = new Set<() => void>();
let mountDrainRaf = 0;

function drainPendingMounts() {
  mountDrainRaf = 0;
  if (pageScrolling || pendingMounts.size === 0) return;
  let mounted = 0;
  for (const task of pendingMounts) {
    pendingMounts.delete(task);
    task();
    mounted += 1;
    if (mounted >= MOUNTS_PER_FRAME) break;
  }
  if (pendingMounts.size > 0 && typeof requestAnimationFrame !== "undefined") {
    mountDrainRaf = requestAnimationFrame(drainPendingMounts);
  }
}

function scheduleDrainMounts() {
  if (pageScrolling || pendingMounts.size === 0 || mountDrainRaf) return;
  if (typeof requestAnimationFrame !== "undefined") {
    mountDrainRaf = requestAnimationFrame(drainPendingMounts);
  } else {
    drainPendingMounts();
  }
}

function onPageScroll() {
  pageScrolling = true;
  if (mountDrainRaf && typeof cancelAnimationFrame !== "undefined") {
    cancelAnimationFrame(mountDrainRaf);
    mountDrainRaf = 0;
  }
  clearTimeout(scrollIdleTimer);
  scrollIdleTimer = setTimeout(() => {
    pageScrolling = false;
    for (const notifyIdle of Array.from(scrollIdleListeners)) notifyIdle();
    scheduleDrainMounts();
  }, SCROLL_IDLE_MS);
}

function observeThumbElement(el: Element, cb: (intersecting: boolean) => void): () => void {
  if (typeof IntersectionObserver === "undefined") {
    cb(true);
    return () => {};
  }
  if (!sharedThumbObserver) {
    sharedThumbObserver = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          thumbCallbacks.get(entry.target)?.(entry.isIntersecting);
        }
      },
      { rootMargin: "320px 0px" },
    );
  }
  if (observedThumbCount === 0 && typeof window !== "undefined") {
    // Capture phase intercepts both window vertical scroll and horizontal .relay-pelican-strip scroll.
    window.addEventListener("scroll", onPageScroll, { passive: true, capture: true });
  }
  thumbCallbacks.set(el, cb);
  sharedThumbObserver.observe(el);
  observedThumbCount += 1;
  return () => {
    thumbCallbacks.delete(el);
    sharedThumbObserver?.unobserve(el);
    observedThumbCount = Math.max(0, observedThumbCount - 1);
    if (observedThumbCount === 0) {
      sharedThumbObserver?.disconnect();
      sharedThumbObserver = null;
      if (typeof window !== "undefined") {
        window.removeEventListener("scroll", onPageScroll, { capture: true });
      }
      clearTimeout(scrollIdleTimer);
      scrollIdleTimer = undefined;
      pageScrolling = false;
      scrollIdleListeners.clear();
      if (mountDrainRaf && typeof cancelAnimationFrame !== "undefined") {
        cancelAnimationFrame(mountDrainRaf);
        mountDrainRaf = 0;
      }
    }
  };
}

function subscribeScrollIdle(onIdle: () => void): () => void {
  if (!pageScrolling) {
    onIdle();
    return () => {};
  }
  scrollIdleListeners.add(onIdle);
  return () => {
    scrollIdleListeners.delete(onIdle);
  };
}

function subscribeNextScrollIdle(onIdle: () => void): () => void {
  let unsubscribe: () => void = () => {};
  let cancelled = false;
  const notifyOnce = () => {
    if (cancelled) return;
    cancelled = true;
    const stop = unsubscribe;
    unsubscribe = () => {};
    stop();
    onIdle();
  };
  unsubscribe = subscribeScrollIdle(notifyOnce);
  return () => {
    if (cancelled) return;
    cancelled = true;
    unsubscribe();
  };
}

function subscribeScrollMount(task: () => void): () => void {
  if (typeof window === "undefined") {
    task();
    return () => {};
  }
  pendingMounts.add(task);
  scheduleDrainMounts();
  return () => {
    pendingMounts.delete(task);
  };
}

function PelicanThumbCard({
  stationId,
  stationName,
  item,
  inView,
  onOpen,
}: {
  stationId: number;
  stationName: string;
  item: RelayPelicanArtworkSummary;
  inView: boolean;
  onOpen: () => void;
}) {
  const ref = useRef<HTMLDivElement | null>(null);
  const [inRange, setInRange] = useState(false);
  const [mounted, setMounted] = useState(false);
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    // A fast scroll can cross several stations per frame. Only commit the last
    // visibility state at rest, so iframes aren't torn down during the gesture.
    let cancelIdle: (() => void) | undefined;
    const unobserve = observeThumbElement(el, (intersecting) => {
      cancelIdle?.();
      cancelIdle = subscribeNextScrollIdle(() => {
        cancelIdle?.();
        cancelIdle = undefined;
        setInRange(intersecting);
        if (!intersecting) {
          setMounted(false);
          setHovered(false);
          setFocused(false);
        }
      });
    });
    return () => {
      cancelIdle?.();
      unobserve();
    };
  }, []);

  const body = useArtworkBody(stationId, item.id, inRange);
  const bodyReady = body?.status === "ready";

  useEffect(() => {
    if (!inRange || !bodyReady) {
      setMounted(false);
      return;
    }
    if (mounted) return;
    return subscribeScrollMount(() => setMounted(true));
  }, [inRange, bodyReady, mounted]);

  const label = `${stationName} · ${item.probe_model || "鹈鹕测智"}`;

  return (
    <div
      ref={ref}
      className="relay-pelican-card"
      onPointerEnter={() => setHovered(true)}
      onPointerLeave={() => setHovered(false)}
      onFocus={() => setFocused(true)}
      onBlur={() => setFocused(false)}
    >
      <div className="relay-pelican-stage">
        {mounted && bodyReady ? (
          <PelicanArtworkPreview html={body.rawHtml} title={label} interactive={false} playing={hovered || focused} />
        ) : (
          <div className="relay-pelican-placeholder">
            {!inRange || !body || body.status === "loading" || (bodyReady && !mounted) ? "加载作品…" : body.status === "invalid" ? "无有效 HTML" : "加载失败"}
          </div>
        )}
        <span className="relay-pelican-zoom-hint" aria-hidden="true">
          <MagnifyingGlassPlus size={11} weight="bold" />放大
        </span>
      </div>
      <div className="relay-pelican-meta">
        <span title={exactTime(item.checked_at)}>{shortTimestamp(item.checked_at)}</span>
        <span className="tabular-nums">{durationLabel(item.latency_ms)}</span>
      </div>
      <button
        type="button"
        className="relay-pelican-trigger"
        tabIndex={inView ? 0 : -1}
        aria-label={`放大查看 ${label}（${exactTime(item.checked_at)}）`}
        onClick={onOpen}
      />
    </div>
  );
}

// Page starts stay anchored to the first item. In a seven-item, three-column
// strip the starts are 0, 3 and 4, so Back from the last group returns to 3.
export function galleryPageStart(first: number, columns: number, count: number, direction: -1 | 1) {
  const max = Math.max(0, count - columns);
  const page = direction > 0 ? Math.floor(first / columns) + 1 : Math.ceil(first / columns) - 1;
  return Math.min(max, Math.max(0, page * columns));
}

function stripLayout(strip: HTMLElement) {
  const style = getComputedStyle(strip);
  const columns = Number(style.getPropertyValue("--columns")) || 1;
  const gap = parseFloat(style.columnGap) || 0;
  const stride = (strip.clientWidth + gap) / columns;
  const first = stride > 0 ? Math.max(0, Math.round(strip.scrollLeft / stride)) : 0;
  return { first, columns, stride };
}

export function RelayPelicanGallery({
  stationId,
  stationName,
  health,
  now,
}: {
  stationId: number;
  stationName: string;
  health?: RelayHealth;
  now: number;
}) {
  const artworks = health?.pelican_artworks || [];
  const [openArtworkId, setOpenArtworkId] = useState<number | null>(null);
  const [mode, setMode] = useState<PelicanPreviewMode>("fit");
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const stripRef = useRef<HTMLDivElement | null>(null);
  const pagingRef = useRef<HTMLSpanElement | null>(null);
  const [edges, setEdges] = useState({ fadeLeft: false, fadeRight: false, first: 0, columns: Infinity });

  useEffect(() => {
    const strip = stripRef.current;
    if (!strip) return;
    const update = () => {
      const { first, columns } = stripLayout(strip);
      const next = computeScrollEdgeState(strip.scrollLeft, strip.clientWidth, strip.scrollWidth);
      const focused = document.activeElement;
      const hidesPager = !next.fadeLeft && !next.fadeRight && pagingRef.current?.contains(focused);
      const focusedSlot = focused?.closest(".relay-pelican-slot");
      const offscreen = focusedSlot && strip.contains(focusedSlot)
        && !Array.from(strip.children).slice(first, first + columns).includes(focusedSlot);
      if (hidesPager || offscreen) {
        strip.children[first]?.querySelector<HTMLButtonElement>(".relay-pelican-trigger")?.focus({ preventScroll: true });
      }
      setEdges(prev => prev.fadeLeft === next.fadeLeft && prev.fadeRight === next.fadeRight
        && prev.first === first && prev.columns === columns ? prev : { ...next, first, columns });
    };
    let scrollRaf = 0;
    const onStripScroll = () => {
      if (scrollRaf) return;
      scrollRaf = requestAnimationFrame(() => {
        scrollRaf = 0;
        update();
      });
    };
    update();
    const observer = typeof ResizeObserver !== "undefined" ? new ResizeObserver(update) : null;
    observer?.observe(strip);
    if (strip.firstElementChild) observer?.observe(strip.firstElementChild);
    strip.addEventListener("scroll", onStripScroll, { passive: true });
    if (!observer) window.addEventListener("resize", update);
    return () => {
      if (scrollRaf) cancelAnimationFrame(scrollRaf);
      observer?.disconnect();
      strip.removeEventListener("scroll", onStripScroll);
      if (!observer) window.removeEventListener("resize", update);
    };
  }, [artworks.length, artworks[0]?.id]);

  const scrollPage = (direction: -1 | 1) => {
    const strip = stripRef.current;
    if (!strip) return;
    const { first, columns, stride } = stripLayout(strip);
    const target = galleryPageStart(first, columns, artworks.length, direction);
    if (target === first) return;
    strip.scrollTo({
      left: target * stride,
      behavior: prefersReducedMotion() ? "auto" : "smooth",
    });
  };

  const openIndex = openArtworkId !== null ? artworks.findIndex((item) => item.id === openArtworkId) : -1;
  const activeItem = openIndex >= 0 ? artworks[openIndex] : null;
  const activeBody = useArtworkBody(stationId, activeItem?.id ?? null, activeItem !== null);

  useEffect(() => {
    if (openArtworkId !== null && activeItem === null) {
      setOpenArtworkId(null);
    }
  }, [openArtworkId, activeItem]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (activeItem) {
      if (!dialog.open && typeof dialog.showModal === "function") {
        dialog.showModal();
      }
    } else if (dialog.open) {
      dialog.close();
    }
  }, [activeItem]);

  useEffect(() => {
    if (!activeItem || artworks.length <= 1) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "ArrowLeft") {
        const nextIdx = (openIndex - 1 + artworks.length) % artworks.length;
        setOpenArtworkId(artworks[nextIdx].id);
      } else if (event.key === "ArrowRight") {
        const nextIdx = (openIndex + 1) % artworks.length;
        setOpenArtworkId(artworks[nextIdx].id);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [activeItem, openIndex, artworks]);

  if (artworks.length === 0) {
    const failedReason = health?.pelican_latest_status && health.pelican_latest_status !== "healthy"
      ? (health.pelican_latest_error ? errorLabels[health.pelican_latest_error] : null) || "最近采样失败"
      : null;
    return (
      <section className="relay-pelican-empty" aria-label="鹈鹕测智画作">
        <span>鹈鹕测智 · SVG 动画</span>
        <span>
          {failedReason
            ? `${failedReason}${health?.pelican_latest_at ? ` · ${relativeTime(health.pelican_latest_at, now)}` : ""}`
            : "等待首次采样"}
        </span>
      </section>
    );
  }

  const stepArtwork = (delta: number) => {
    if (openIndex < 0 || artworks.length <= 1) return;
    const nextIdx = (openIndex + delta + artworks.length) % artworks.length;
    setOpenArtworkId(artworks[nextIdx].id);
  };

  return (
    <section className="relay-pelican-section" aria-label={`${stationName} 鹈鹕测智画作`}>
      <div className="relay-pelican-heading">
        <span>
          鹈鹕测智 <span>· 近 7 天 {artworks.length} 张<span className="relay-pelican-long-label">实测画作</span></span>
        </span>
        <span ref={pagingRef} className="relay-pelican-paging">
          {artworks[0]?.checked_at ? (
            <time dateTime={artworks[0].checked_at} title={exactTime(artworks[0].checked_at)}>
              {relativeTime(artworks[0].checked_at, now)}绘制
            </time>
          ) : null}
          {(edges.fadeLeft || edges.fadeRight) && (
            <>
              <button type="button" aria-label="上一组作品" aria-disabled={!edges.fadeLeft} onClick={() => scrollPage(-1)}>
                <CaretLeft size={16} weight="bold" aria-hidden />
              </button>
              <button type="button" aria-label="下一组作品" aria-disabled={!edges.fadeRight} onClick={() => scrollPage(1)}>
                <CaretRight size={16} weight="bold" aria-hidden />
              </button>
            </>
          )}
        </span>
      </div>
      <div className="relay-pelican-strip" role="list" ref={stripRef}>
        {artworks.map((item, index) => (
          <div key={item.id} role="listitem" className="relay-pelican-slot">
            <PelicanThumbCard
              stationId={stationId}
              stationName={stationName}
              item={item}
              inView={index >= edges.first && index < edges.first + edges.columns}
              onOpen={() => {
                setMode("fit");
                setOpenArtworkId(item.id);
              }}
            />
          </div>
        ))}
      </div>

      <dialog
        ref={dialogRef}
        className="relay-pelican-dialog"
        aria-label={`${stationName} 鹈鹕测智大图预览`}
        onClose={() => setOpenArtworkId(null)}
        onClick={(e) => {
          if (e.target === dialogRef.current) setOpenArtworkId(null);
        }}
      >
        {activeItem ? (
          <div className="relay-pelican-modal">
            <header className="relay-pelican-modal-head relay-pelican-modal-head--glass">
              <LiquidGlassLayers variant="regular" cornerRadius={0} displacementScale={0} />
              <div className="min-w-0">
                <h4 className="truncate text-sm font-semibold text-[color:var(--ink)]">
                  {stationName}
                  {activeItem.probe_model ? <span className="mono ml-2 text-xs font-normal text-[color:var(--muted)]">{activeItem.probe_model}</span> : null}
                </h4>
                <p className="mt-0.5 flex flex-wrap items-center gap-x-2 text-xs text-[color:var(--muted)]">
                  <span>{exactTime(activeItem.checked_at)}</span>
                  <span className="tabular-nums">耗时 {durationLabel(activeItem.latency_ms)}</span>
                  {activeItem.first_token_ms !== null ? <span className="tabular-nums">首字 {durationLabel(activeItem.first_token_ms)}</span> : null}
                  {artworks.length > 1 ? <span className="tabular-nums">{openIndex + 1} / {artworks.length}</span> : null}
                </p>
              </div>
              <div className="flex shrink-0 items-center gap-1.5">
                <div role="group" aria-label="缩放方式" className="relay-pelican-mode-toggle">
                  <SlidingThumb activeKey={mode} className="rounded-[6px]" />
                  {(["fit", "actual"] as const).map((m) => (
                    <button
                      key={m}
                      type="button"
                      aria-pressed={mode === m}
                      data-active={mode === m ? "true" : "false"}
                      onClick={() => setMode(m)}
                    >
                      {m === "fit" ? "自适应" : "原始尺寸"}
                    </button>
                  ))}
                </div>
                <button
                  type="button"
                  className="relay-pelican-icon-btn"
                  aria-label="关闭预览"
                  onClick={() => setOpenArtworkId(null)}
                >
                  <X size={16} />
                </button>
              </div>
            </header>

            <div className="relay-pelican-modal-stage">
              {activeBody?.status === "ready" ? (
                <PelicanArtworkPreview
                  key={activeItem.id}
                  html={activeBody.rawHtml}
                  mode={mode}
                  interactive={true}
                  title={`${stationName} · ${activeItem.probe_model || "鹈鹕测智"}`}
                />
              ) : (
                <div className="relay-pelican-placeholder">
                  {!activeBody || activeBody.status === "loading" ? "正在加载作品…" : activeBody.status === "invalid" ? "该输出未包含有效 HTML/SVG" : "作品加载失败"}
                </div>
              )}

              {artworks.length > 1 ? (
                <div className="relay-pelican-float-dock" role="group" aria-label="画作切换控制">
                  <LiquidGlassLayers variant="clear" cornerRadius={999} displacementScale={22} aberrationIntensity={1.1} />
                  <button
                    type="button"
                    className="relay-pelican-float-btn"
                    aria-label="上一张作品"
                    onClick={() => stepArtwork(-1)}
                  >
                    <CaretLeft size={16} weight="bold" />
                  </button>
                  <span className="relay-pelican-float-count">{openIndex + 1} / {artworks.length}</span>
                  <button
                    type="button"
                    className="relay-pelican-float-btn"
                    aria-label="下一张作品"
                    onClick={() => stepArtwork(1)}
                  >
                    <CaretRight size={16} weight="bold" />
                  </button>
                </div>
              ) : null}
            </div>

            <footer className="relay-pelican-modal-foot">
              作品在隔离沙箱中预览，无法读取主站凭据与 Cookie；受模型输出上限影响，局部细节可能不完整，主要看整体风格与完成度。
            </footer>
          </div>
        ) : null}
      </dialog>
    </section>
  );
}
