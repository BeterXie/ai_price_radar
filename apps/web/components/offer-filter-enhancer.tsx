"use client";

import { useEffect, useRef, useState, useTransition } from "react";
import { useRouter } from "next/navigation";
import { ArrowsDownUp } from "@phosphor-icons/react";
import { buildFilterHref, SORT_OPTIONS } from "@/lib/search";

export type PricePreset = { label: string; min: string; max: string };

export function resolvePricePresetClick(
  currentMin: string,
  currentMax: string,
  preset: PricePreset,
): { min: string; max: string } {
  const isCurrentlyActive = currentMin.trim() === preset.min && currentMax.trim() === preset.max;
  if (isCurrentlyActive) return { min: "", max: "" };
  return { min: preset.min, max: preset.max };
}

/**
 * Updates the enclosing filter form's min_price/max_price inputs in place so
 * clicking a price preset never discards unsaved edits in other form fields,
 * and stays synchronized when the user manually edits either price input.
 */
export function OfferPricePresets({
  presets,
  initialMin,
  initialMax,
}: {
  presets: readonly PricePreset[];
  initialMin: string;
  initialMax: string;
}) {
  const groupRef = useRef<HTMLDivElement>(null);
  const [selected, setSelected] = useState<{ min: string; max: string }>({ min: initialMin, max: initialMax });

  useEffect(() => {
    setSelected({ min: initialMin, max: initialMax });
  }, [initialMin, initialMax]);

  useEffect(() => {
    const form = groupRef.current?.closest("form");
    if (!form) return;
    const syncFromInputs = () => {
      const minInput = form.elements.namedItem("min_price") as HTMLInputElement | null;
      const maxInput = form.elements.namedItem("max_price") as HTMLInputElement | null;
      setSelected({
        min: (minInput?.value || "").trim(),
        max: (maxInput?.value || "").trim(),
      });
    };
    const onInputOrChange = (event: Event) => {
      const target = event.target;
      if (target instanceof HTMLInputElement && (target.name === "min_price" || target.name === "max_price")) {
        syncFromInputs();
      }
    };
    form.addEventListener("input", onInputOrChange);
    form.addEventListener("change", onInputOrChange);
    return () => {
      form.removeEventListener("input", onInputOrChange);
      form.removeEventListener("change", onInputOrChange);
    };
  }, []);

  return (
    <div ref={groupRef} className="offer-price-presets" role="group" aria-label="快捷价格区间">
      {presets.map((preset) => {
        const active = selected.min === preset.min && selected.max === preset.max;
        return (
          <button
            key={preset.label}
            type="button"
            className="offer-price-preset"
            aria-pressed={active}
            data-active={active ? "true" : undefined}
            onClick={(event) => {
              const form = event.currentTarget.form;
              const minInput = form?.elements.namedItem("min_price") as HTMLInputElement | null;
              const maxInput = form?.elements.namedItem("max_price") as HTMLInputElement | null;
              const liveMin = minInput ? minInput.value : selected.min;
              const liveMax = maxInput ? maxInput.value : selected.max;
              const next = resolvePricePresetClick(liveMin, liveMax, preset);
              if (minInput) minInput.value = next.min;
              if (maxInput) maxInput.value = next.max;
              setSelected(next);
            }}
          >
            {preset.label}
          </button>
        );
      })}
    </div>
  );
}

export function OfferSortControl({
  action,
  currentFilters,
  value,
  hasSearch,
}: {
  action: string;
  currentFilters: Record<string, string>;
  value: string;
  hasSearch: boolean;
}) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();

  return (
    <label className="offer-sort-control" aria-busy={pending}>
      <ArrowsDownUp size={14} aria-hidden="true" />
      <select
        name="sort"
        aria-label="报价排序"
        value={value}
        disabled={pending}
        onChange={(event) => {
          const next = event.target.value;
          startTransition(() => {
            router.push(buildFilterHref(action, currentFilters, { sort: next || null }), { scroll: false });
          });
        }}
      >
        {SORT_OPTIONS.map((opt) => (
          <option key={opt.value || "default"} value={opt.value}>
            {opt.value === "" && hasSearch && "searchLabel" in opt ? opt.searchLabel : opt.label}
          </option>
        ))}
      </select>
    </label>
  );
}

export function closeFilterDisclosure(
  disclosure: { open: boolean; contains(node: Node | null): boolean; querySelector(selector: string): { focus(): void } | null },
  activeElement: Node | null,
  restoreFocus: boolean,
): boolean {
  if (!disclosure.open) return false;
  const hadInternalFocus = restoreFocus && activeElement !== null && disclosure.contains(activeElement);
  disclosure.open = false;
  if (hadInternalFocus) {
    disclosure.querySelector(":scope > summary")?.focus();
  }
  return hadInternalFocus;
}

/**
 * Closes open `.offer-filter-disclosure` drawers on Escape key, outside click,
 * or URL filter navigation so users never get stuck with an open panel.
 * Restores focus to the disclosure summary when closed via Escape from inside.
 */
export function FilterDisclosureBehavior({ scopeKey }: { scopeKey: string }) {
  useEffect(() => {
    const closeAll = (restoreFocus: boolean) => {
      document.querySelectorAll<HTMLDetailsElement>("details.offer-filter-disclosure[open]").forEach((el) => {
        closeFilterDisclosure(el, document.activeElement, restoreFocus);
      });
    };
    closeAll(false);
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") closeAll(true);
    };
    const onPointerDown = (event: MouseEvent) => {
      const target = event.target;
      if (!(target instanceof Node)) return;
      document.querySelectorAll<HTMLDetailsElement>("details.offer-filter-disclosure[open]").forEach((el) => {
        if (!el.contains(target)) el.open = false;
      });
    };
    document.addEventListener("keydown", onKeyDown);
    document.addEventListener("mousedown", onPointerDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("mousedown", onPointerDown);
    };
  }, [scopeKey]);

  return null;
}
