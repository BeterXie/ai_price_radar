"use client";

import { useEffect, useRef, type ReactNode } from "react";
import { isFinePointer, prefersReducedMotion, prefersReducedTransparency } from "@/lib/spring";

export type LiquidGlassVariant = "regular" | "compact" | "clear";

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
    let nextAngle = 135;
    let active = false;

    const flush = () => {
      raf = 0;
      parent.style.setProperty("--lg-angle", `${nextAngle.toFixed(1)}deg`);
    };

    const onMove = (event: PointerEvent) => {
      const rect = parent.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      const mx = ((event.clientX - rect.left) / rect.width - 0.5) * 2;
      const my = ((event.clientY - rect.top) / rect.height - 0.5) * 2;
      nextAngle = 135 + mx * 46 + my * 18;
      if (!raf) raf = requestAnimationFrame(flush);
    };

    const onLeave = () => {
      nextAngle = 135;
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
        parent.style.removeProperty("--lg-angle");
      }
    };

    syncListeners();
    motionMq?.addEventListener?.("change", syncListeners);
    transparencyMq?.addEventListener?.("change", syncListeners);

    return () => {
      motionMq?.removeEventListener?.("change", syncListeners);
      transparencyMq?.removeEventListener?.("change", syncListeners);
      if (raf) cancelAnimationFrame(raf);
      if (active) {
        parent.removeEventListener("pointermove", onMove);
        parent.removeEventListener("pointerleave", onLeave);
      }
    };
  }, [interactive]);

  return (
    <span ref={hostRef} className={`lg-layers ${className}`.trim()} data-lg-variant={variant} aria-hidden="true">
      <span className="lg-warp" />
      <span className="lg-scrim" />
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
