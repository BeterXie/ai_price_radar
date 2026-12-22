"use client";

import { useEffect, useState } from "react";
import { ArrowUp } from "@phosphor-icons/react";
import { LiquidGlassLayers } from "@/components/motion/liquid-glass";
import { prefersReducedMotion } from "@/lib/spring";

export function BackToTop() {
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const updateVisibility = () => setVisible(window.scrollY > 640);
    updateVisibility();
    window.addEventListener("scroll", updateVisibility, { passive: true });
    return () => window.removeEventListener("scroll", updateVisibility);
  }, []);

  return (
    <button
      type="button"
      onClick={() => window.scrollTo({ top: 0, behavior: prefersReducedMotion() ? "auto" : "smooth" })}
      aria-label="回到页面顶部"
      aria-hidden={!visible || undefined}
      inert={!visible || undefined}
      tabIndex={visible ? 0 : -1}
      title="回到顶部"
      data-visible={visible ? "true" : "false"}
      className="floating-back-to-top lg-chrome icon-bloom fixed right-5 bottom-5 z-40 grid h-11 w-11 place-items-center rounded-full border text-[color:var(--ink)] md:right-8 md:bottom-8"
    >
      <LiquidGlassLayers variant="compact" cornerRadius={22} displacementScale={20} aberrationIntensity={1.0} />
      <ArrowUp size={20} weight="bold" aria-hidden="true" />
    </button>
  );
}
