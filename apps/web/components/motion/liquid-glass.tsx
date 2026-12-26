"use client";

import { useEffect, useRef, type ReactNode } from "react";
import { isFinePointer, prefersReducedMotion, prefersReducedTransparency } from "@/lib/spring";

export type LiquidGlassVariant = "regular" | "compact" | "clear" | "dialog";

/** For panels unmounted on dismissal. Commits and navigation close immediately. */
export function dismissGlassDialog(panel: HTMLElement | null, close: () => void) {
  if (!panel?.animate || prefersReducedMotion() || document.hidden) {
    close();
    return;
  }
  if (panel.hasAttribute("data-leaving")) return;
  panel.setAttribute("data-leaving", "");
  panel.inert = true;
  const sheet = panel.matches(".quote-dialog") && matchMedia("(max-width: 700px)").matches;
  const exit = panel.animate(
    [{ opacity: 0, transform: sheet ? "translateY(100%)" : "translateY(8px) scale(.975)" }],
    { duration: sheet ? 190 : 145, easing: "cubic-bezier(.4,0,.75,.35)", fill: "forwards" },
  );
  const finish = () => { if (panel.isConnected) close(); };
  void exit.finished.then(finish, finish);
}

export interface LiquidGlassLayersProps {
  variant?: LiquidGlassVariant;
  cornerRadius?: number;
  displacementScale?: number;
  aberrationIntensity?: number;
  interactive?: boolean;
  className?: string;
}

/**
 * Pure optical backdrop + specular bevel rim layers that can be dropped inside any
 * existing positioned floating container (nav, popover, sticky bar, floating button)
 * without altering the parent's semantic tag, grid/flex layout, or test assertions.
 *
 * Strictly obeys Chromium Backdrop-Root & compositor rules:
 * - No `isolation: isolate` on root
 * - No `mix-blend-mode` inside positioned `z-index` contexts
 * - Pure CSS `backdrop-filter` on transparent `.lg-warp` (never broken by `url(#id)`
 *   inside `backdrop-filter`), kept separate from adaptive `.lg-scrim`
 * - Pointer-reactive dual specular + subtle chromatic bevel rings (`--lg-angle`)
 * - Automatic opaque fallback under `prefers-reduced-transparency` / `prefers-contrast`
 */
export function LiquidGlassLayers({
  variant = "regular",
  interactive = true,
  className = "",
}: LiquidGlassLayersProps) {
  const hostRef = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    const marker = hostRef.current;
    const parent = marker?.parentElement;
    if (!parent || !interactive || !isFinePointer()) return;

    const motionMq = window.matchMedia?.("(prefers-reduced-motion: reduce)");
    const transparencyMq = window.matchMedia?.("(prefers-reduced-transparency: reduce), (prefers-contrast: more)");

    let raf = 0;
    let pointer: PointerEvent | null = null;
    let active = false;

    const flush = () => {
      raf = 0;
      if (!pointer) {
        marker.style.removeProperty("--lg-angle");
        return;
      }
      const rect = parent.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      const mx = ((pointer.clientX - rect.left) / rect.width - 0.5) * 2;
      const my = ((pointer.clientY - rect.top) / rect.height - 0.5) * 2;
      // Only the decorative layer inherits this value, never the form or list.
      marker.style.setProperty("--lg-angle", `${(135 + mx * 46 + my * 18).toFixed(1)}deg`);
    };

    const onMove = (event: PointerEvent) => {
      if (event.pointerType === "touch") return;
      pointer = event;
      if (!raf) raf = requestAnimationFrame(flush);
    };

    const onLeave = () => {
      pointer = null;
      if (!raf) raf = requestAnimationFrame(flush);
    };

    const syncListeners = () => {
      const shouldEnable = !prefersReducedMotion() && !prefersReducedTransparency();
      if (shouldEnable && !active) {
        active = true;
        parent.addEventListener("pointermove", onMove, { passive: true });
        parent.addEventListener("pointerleave", onLeave, { passive: true });
      } else if (!shouldEnable && active) {
        active = false;
        if (raf) {
          cancelAnimationFrame(raf);
          raf = 0;
        }
        parent.removeEventListener("pointermove", onMove);
        parent.removeEventListener("pointerleave", onLeave);
        pointer = null;
        marker.style.removeProperty("--lg-angle");
      }
    };

    syncListeners();
    motionMq?.addEventListener?.("change", syncListeners);
    transparencyMq?.addEventListener?.("change", syncListeners);

    return () => {
      motionMq?.removeEventListener?.("change", syncListeners);
      transparencyMq?.removeEventListener?.("change", syncListeners);
      if (raf) cancelAnimationFrame(raf);
      marker.style.removeProperty("--lg-angle");
      if (active) {
        parent.removeEventListener("pointermove", onMove);
        parent.removeEventListener("pointerleave", onLeave);
      }
    };
  }, [interactive]);

  return (
    <span ref={hostRef} className={`lg-layers ${className}`.trim()} data-lg-variant={variant} aria-hidden="true">
      {variant === "dialog" ? <span className="lg-reflection" /> : (
        <>
          <span className="lg-warp" />
          <span className="lg-scrim" />
        </>
      )}
      <span className="lg-rim lg-rim--primary" />
      <span className="lg-rim lg-rim--counter" />
      <span className="lg-rim lg-rim--prism" />
    </span>
  );
}

export function LiquidGlassSurface({
  children,
  className = "",
  variant = "regular",
  cornerRadius = 18,
  displacementScale,
  aberrationIntensity,
  interactive = true,
}: LiquidGlassLayersProps & { children: ReactNode }) {
  return (
    <div className={`lg-surface ${className}`.trim()} data-lg-variant={variant}>
      <LiquidGlassLayers
        variant={variant}
        cornerRadius={cornerRadius}
        displacementScale={displacementScale}
        aberrationIntensity={aberrationIntensity}
        interactive={interactive}
      />
      <div className="lg-content">{children}</div>
    </div>
  );
}
