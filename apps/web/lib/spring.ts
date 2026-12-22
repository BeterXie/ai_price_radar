export interface SpringDriver {
  setTarget(next: number): void;
  snap(value: number): void;
  getValue(): number;
  destroy(): void;
}

export function prefersReducedMotion(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return false;
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

export function prefersReducedTransparency(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return false;
  return (
    window.matchMedia("(prefers-reduced-transparency: reduce)").matches ||
    window.matchMedia("(prefers-contrast: more)").matches
  );
}

export function isFinePointer(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return false;
  return window.matchMedia("(hover: hover) and (pointer: fine)").matches;
}

/**
 * Bencho frame-rate-independent, dt-clamped interruptible spring.
 * Normalized to 60Hz (16.67ms), clamps dt <= 2.5 frames to prevent tab-switch jumps,
 * and stops requestAnimationFrame completely once settled (zero idle CPU).
 */
export function createInterruptibleSpring(
  initial: number,
  onUpdate: (value: number) => void,
  options: { speed?: number; precision?: number; immediate?: boolean } = {},
): SpringDriver {
  const speed = Math.max(0, Math.min(100, options.speed ?? 52));
  const precision = options.precision ?? 0.02;
  const k = 0.08 + (speed / 100) * 0.16;
  const d = 0.62 + (speed / 100) * 0.2;

  let x = initial;
  let v = 0;
  let target = initial;
  let raf = 0;
  let prev = 0;

  const stop = () => {
    if (raf && typeof cancelAnimationFrame === "function") {
      cancelAnimationFrame(raf);
    }
    raf = 0;
    prev = 0;
  };

  const tick = (now: number) => {
    const dt = prev ? Math.min(2.5, Math.max(0, (now - prev) / 16.67)) : 1;
    prev = now;
    v += (target - x) * k * dt;
    v *= d ** dt;
    x += v * dt;

    if (Math.abs(target - x) < precision && Math.abs(v) < precision) {
      x = target;
      v = 0;
      raf = 0;
      prev = 0;
      onUpdate(x);
      return;
    }

    onUpdate(x);
    raf = requestAnimationFrame(tick);
  };

  return {
    setTarget(next: number) {
      if (!Number.isFinite(next)) return;
      target = next;
      if (options.immediate || prefersReducedMotion() || typeof requestAnimationFrame !== "function") {
        stop();
        x = next;
        v = 0;
        onUpdate(x);
        return;
      }
      if (Math.abs(target - x) < precision && Math.abs(v) < precision) {
        stop();
        x = target;
        v = 0;
        onUpdate(x);
        return;
      }
      if (!raf) {
        prev = 0;
        raf = requestAnimationFrame(tick);
      }
    },
    snap(value: number) {
      if (!Number.isFinite(value)) return;
      stop();
      target = value;
      x = value;
      v = 0;
      onUpdate(x);
    },
    getValue() {
      return x;
    },
    destroy() {
      stop();
    },
  };
}

/**
 * Clipboard copy helper with offscreen textarea fallback (Bencho copy-teNQLv83 pattern).
 */
export async function copyToClipboard(text: string): Promise<boolean> {
  if (!text) return false;
  if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // Fall through to legacy execCommand path.
    }
  }
  if (typeof document === "undefined") return false;
  const prevActive = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.style.position = "fixed";
  area.style.opacity = "0";
  area.style.pointerEvents = "none";
  document.body.appendChild(area);
  try {
    area.select();
    return document.execCommand("copy");
  } catch {
    return false;
  } finally {
    area.remove();
    prevActive?.focus({ preventScroll: true });
  }
}
