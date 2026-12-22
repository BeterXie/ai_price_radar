"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { computeScrollEdgeState, type ScrollEdgeState } from "@/lib/scroll-rail";
import { prefersReducedMotion } from "@/lib/spring";

const REVEAL_PADDING_PX = 20;

export function CatalogScrollNav({
  children,
  className,
  label,
  activeKey,
  as = "nav",
  role,
  autoScrollActive = true,
}: {
  children: ReactNode;
  className: string;
  label: string;
  activeKey: string;
  as?: "nav" | "div";
  role?: string;
  autoScrollActive?: boolean;
}) {
  const ref = useRef<HTMLDivElement & HTMLElement>(null);
  const [edges, setEdges] = useState<ScrollEdgeState>({ fadeLeft: false, fadeRight: false });
  const initialRef = useRef(true);

  useEffect(() => {
    const row = ref.current;
    if (!row) return;
    let raf = 0;

    const syncEdges = () => {
      const next = computeScrollEdgeState(row.scrollLeft, row.clientWidth, row.scrollWidth);
      setEdges((prev) =>
        prev.fadeLeft === next.fadeLeft && prev.fadeRight === next.fadeRight ? prev : next
      );
    };

    const onScroll = () => {
      if (raf) return;
      raf = requestAnimationFrame(() => {
        raf = 0;
        syncEdges();
      });
    };

    const scrollSmoothlyTo = (left: number) => {
      const target = Math.max(0, left);
      const useSmooth = !initialRef.current && !prefersReducedMotion();
      if (typeof row.scrollTo === "function") {
        row.scrollTo({ left: target, behavior: useSmooth ? "smooth" : "auto" });
      } else {
        row.scrollLeft = target;
      }
    };

    const revealSelection = () => {
      if (autoScrollActive && row.clientWidth && row.scrollWidth > row.clientWidth) {
        const active = row.querySelector<HTMLElement>('[aria-current="page"], [data-active="true"]');
        if (active) {
          const bounds = row.getBoundingClientRect();
          const selected = active.getBoundingClientRect();
          // Scroll only the tab strip; the product list must keep its vertical position.
          if (row.classList.contains("catalog-sources") && active.previousElementSibling === row.firstElementChild &&
              selected.right + row.scrollLeft <= bounds.right - REVEAL_PADDING_PX) {
            // Keep the reset link visible next to the first platform when both fit.
            scrollSmoothlyTo(0);
          } else if (selected.left < bounds.left + REVEAL_PADDING_PX) {
            scrollSmoothlyTo(row.scrollLeft + selected.left - bounds.left - REVEAL_PADDING_PX);
          } else if (selected.right > bounds.right - REVEAL_PADDING_PX) {
            scrollSmoothlyTo(row.scrollLeft + selected.right - bounds.right + REVEAL_PADDING_PX);
          }
        }
      }
      initialRef.current = false;
      syncEdges();
    };
    revealSelection();
    row.addEventListener("scroll", onScroll, { passive: true });
    const observer = typeof ResizeObserver !== "undefined" ? new ResizeObserver(revealSelection) : null;
    observer?.observe(row);
    return () => {
      if (raf) cancelAnimationFrame(raf);
      row.removeEventListener("scroll", onScroll);
      observer?.disconnect();
    };
  }, [activeKey, autoScrollActive]);

  const combinedClass = `scroll-rail ${className}`.trim();
  const dataAttrs = {
    "data-fade-left": edges.fadeLeft ? "true" : undefined,
    "data-fade-right": edges.fadeRight ? "true" : undefined,
  };

  if (as === "div") {
    return (
      <div ref={ref} className={combinedClass} role={role} aria-label={label} {...dataAttrs}>
        {children}
      </div>
    );
  }
  return (
    <nav ref={ref} className={combinedClass} aria-label={label} {...dataAttrs}>
      {children}
    </nav>
  );
}
