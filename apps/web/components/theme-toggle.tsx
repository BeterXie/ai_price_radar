"use client";

import { useEffect, useState, type RefObject } from "react";
import { Check, Desktop, Moon, Sun } from "@phosphor-icons/react";
import { LiquidGlassLayers } from "@/components/motion/liquid-glass";
import { THEME_COOKIE, type ThemeMode } from "@/lib/theme";

const options = [
  { mode: "system", label: "跟随系统", Icon: Desktop },
  { mode: "light", label: "浅色模式", Icon: Sun },
  { mode: "dark", label: "深色模式", Icon: Moon },
] as const;

export function ThemeToggle({ menu }: { menu: RefObject<HTMLDetailsElement | null> }) {
  const [mode, setMode] = useState<ThemeMode>("system");

  useEffect(() => {
    const root = document.documentElement;
    const current = root.dataset.themeMode;
    if (current === "light" || current === "dark") setMode(current);
    const system = window.matchMedia("(prefers-color-scheme: dark)");
    const sync = () => {
      if (root.dataset.themeMode === "system") root.dataset.theme = system.matches ? "dark" : "light";
    };
    sync();
    system.addEventListener("change", sync);
    return () => system.removeEventListener("change", sync);
  }, []);

  function close() {
    if (!menu.current) return;
    menu.current.open = false;
    menu.current.querySelector("summary")?.focus({ preventScroll: true });
  }

  function choose(next: ThemeMode) {
    const root = document.documentElement;
    root.dataset.themeMode = next;
    if (next === "system") root.dataset.theme = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    else root.dataset.theme = next;
    setMode(next);
    try {
      document.cookie = `${THEME_COOKIE}=${next}; Path=/; Max-Age=${next === "system" ? 0 : 31536000}; SameSite=Lax`;
    } catch {
      // With cookies disabled the choice still applies to this page.
    }
    close();
  }

  return (
    <details className="theme-toggle" ref={menu} onKeyDown={event => {
      if (event.key === "Escape" && event.currentTarget.open) close();
    }}>
      <summary title="切换明暗模式" aria-label="切换明暗模式">
        <Moon className="theme-moon" size={20} aria-hidden />
        <Sun className="theme-sun" size={20} aria-hidden />
      </summary>
      <div role="group" aria-label="外观" className="lg-chrome">
        <LiquidGlassLayers variant="regular" cornerRadius={16} />
        {options.map(({ mode: value, label, Icon }) => (
          <button key={value} type="button" aria-pressed={mode === value} onClick={() => choose(value)}>
            <Icon size={18} aria-hidden />{label}
            {mode === value && <Check size={16} weight="bold" aria-hidden />}
          </button>
        ))}
      </div>
    </details>
  );
}
