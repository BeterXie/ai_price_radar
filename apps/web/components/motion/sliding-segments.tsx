"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";

const ACTIVE_SELECTOR =
  ':scope > [aria-pressed="true"], :scope > [aria-selected="true"], :scope > [aria-current="page"], :scope > [aria-current="true"], :scope > [data-active="true"]';

/**
 * Drops a single GPU-composited sliding active indicator inside any segmented control
 * or floating tab bar. Measures the active direct child via ResizeObserver and glides
 * via `transform: translate3d(...)` without breaking SSR markup or child semantics.
 */
export function SlidingThumb({
  activeKey,
  className = "",
  insetY = 0,
}: {
  activeKey: string | number | null | undefined;
  className?: string;
  insetY?: number;
}) {
  const thumbRef = useRef<HTMLSpanElement>(null);
  const [box, setBox] = useState<{ x: number; y: number; w: number; h: number } | null>(null);
  const hasAnimatedRef = useRef(false);

  useEffect(() => {
    const thumb = thumbRef.current;
    const parent = thumb?.parentElement;
    if (!parent) return;

    const measure = () => {
      const target = parent.querySelector<HTMLElement>(ACTIVE_SELECTOR);
      if (!target) {
        parent.removeAttribute("data-sliding-ready");
        setBox(null);
        return;
      }
      const x = target.offsetLeft;
      const y = target.offsetTop + insetY;
      const w = target.offsetWidth;
      const h = Math.max(0, target.offsetHeight - insetY * 2);
      if (w <= 0 || h <= 0) {
        parent.removeAttribute("data-sliding-ready");
        setBox(null);
        return;
      }
      parent.setAttribute("data-sliding-ready", "true");
      setBox((prev) => {
        if (prev && prev.x === x && prev.y === y && prev.w === w && prev.h === h) return prev;
        return { x, y, w, h };
      });
      if (!hasAnimatedRef.current) {
        requestAnimationFrame(() => {
          hasAnimatedRef.current = true;
          thumbRef.current?.setAttribute("data-animate", "true");
        });
      }
    };

    measure();
    const observer = typeof ResizeObserver !== "undefined" ? new ResizeObserver(measure) : null;
    observer?.observe(parent);
    Array.from(parent.children).forEach((child) => {
      if (child !== thumb) observer?.observe(child);
    });
    window.addEventListener("resize", measure, { passive: true });
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [activeKey, insetY]);

  return (
    <span
      ref={thumbRef}
      aria-hidden="true"
      className={`sliding-thumb ${className}`.trim()}
      data-visible={box ? "true" : "false"}
      style={
        box
          ? {
              width: `${box.w}px`,
              height: `${box.h}px`,
              transform: `translate3d(${box.x}px, ${box.y}px, 0)`,
            }
          : undefined
      }
    />
  );
}

/**
 * Convenience client wrapper for Server Components that need a gliding segmented thumb.
 */
export function SlidingGroup({
  activeKey,
  className = "",
  role,
  ariaLabel,
  as = "div",
  children,
}: {
  activeKey: string | number | null | undefined;
  className?: string;
  role?: string;
  ariaLabel?: string;
  as?: "div" | "nav";
  children: ReactNode;
}) {
  const combined = `sliding-group ${className}`.trim();
  if (as === "nav") {
    return (
      <nav className={combined} aria-label={ariaLabel}>
        <SlidingThumb activeKey={activeKey} />
        {children}
      </nav>
    );
  }
  return (
    <div className={combined} role={role} aria-label={ariaLabel}>
      <SlidingThumb activeKey={activeKey} />
      {children}
    </div>
  );
}
