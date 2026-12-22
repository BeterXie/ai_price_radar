"use client";

import { FormEvent, useEffect, useId, useRef, useState, useTransition } from "react";
import { useRouter } from "next/navigation";
import { ArrowRight, ArrowUpRight, CircleNotch, MagnifyingGlass, X } from "@phosphor-icons/react";
import { AppMark } from "./platform-icon";
import { LiquidGlassLayers } from "@/components/motion/liquid-glass";
import { PRODUCTS_PATH } from "@/lib/catalog";
import { buildSearchHref, normalizeSearchQuery } from "@/lib/search";

export function SearchBox({
  suggestions, defaultValue = "", filters = {}, action = "/products", compact = false,
  placeholder = "搜索商品、店铺或详情关键词（如 真机cdk）",
  mobilePlaceholder = "搜索商品、店铺或关键词",
}: {
  suggestions?: { name: string; slug: string; brand: string }[];
  defaultValue?: string;
  filters?: Record<string, string>;
  action?: string;
  compact?: boolean;
  placeholder?: string;
  mobilePlaceholder?: string;
}) {
  const [value, setValue] = useState(defaultValue);
  const [isCompactViewport, setIsCompactViewport] = useState(false);
  const [pending, startTransition] = useTransition();
  const router = useRouter();
  const input = useRef<HTMLInputElement>(null);
  const id = useId();
  const [showOptions, setShowOptions] = useState(false);
  const [active, setActive] = useState(-1);
  const term = normalizeSearchQuery(value).toLowerCase().replace(/[ -]/g, "");
  const matches = suggestions?.filter(p => [p.name, p.brand, p.slug].some(
    text => text.toLowerCase().replace(/[ -]/g, "").includes(term),
  )).slice(0, 5) ?? [];
  const open = showOptions && matches.length > 0;
  useEffect(() => {
    if (open && active >= 0) document.getElementById(`${id}-${active}`)?.scrollIntoView({ block: "nearest" });
  }, [active, id, open]);

  function choose(index: number) {
    const match = matches[index];
    if (!match) return;
    setShowOptions(false);
    startTransition(() => router.push(`${PRODUCTS_PATH}/${encodeURIComponent(match.slug)}`));
  }

  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") return;
    const media = window.matchMedia("(max-width: 639px)");
    const sync = () => setIsCompactViewport(media.matches);
    sync();
    media.addEventListener("change", sync);
    return () => media.removeEventListener("change", sync);
  }, []);
  const activePlaceholder = isCompactViewport ? mobilePlaceholder : placeholder;

  function search(nextValue: string) {
    const query = normalizeSearchQuery(nextValue);
    setValue(query);
    setShowOptions(false);
    startTransition(() => router.push(buildSearchHref(action, query, filters), { scroll: !compact }));
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    search(input.current?.value ?? value);
  }

  function submitLabel() {
    if (pending) return <><CircleNotch size={16} className="motion-safe:animate-spin" aria-hidden="true" />搜索中</>;
    if (suggestions) return <ArrowRight size={21} weight="bold" aria-hidden="true" />;
    if (compact) return "搜索";
    return <>查报价 <ArrowRight size={16} weight="bold" /></>;
  }
  return (
    <form action={action} method="get" onSubmit={submit} role="search" aria-label={placeholder} aria-busy={pending} className={`search-shell flex w-full items-center gap-2 p-2 focus-within:border-[color:var(--focus)]${compact ? " search-shell-compact" : ""}`}>
      {Object.entries(filters).filter(([name, value]) => value && !["q", "page", "offset", "snapshot"].includes(name)).map(([name, value]) => <input key={name} type="hidden" name={name} value={value} />)}
      <MagnifyingGlass size={compact ? 18 : 22} className="ml-2 shrink-0 text-[color:var(--muted)]" aria-hidden="true" />
      <input
        ref={input}
        type="search"
        {...(suggestions ? {
          role: "combobox",
          "aria-autocomplete": "list" as const,
          "aria-expanded": open,
          "aria-controls": open ? id : undefined,
          "aria-activedescendant": open && matches[active] ? `${id}-${active}` : undefined,
        } : {})}
        name="q"
        value={value}
        onFocus={() => { setShowOptions(true); setActive(-1); }}
        onBlur={() => setShowOptions(false)}
        onClick={() => { setShowOptions(true); setActive(-1); }}
        onChange={(event) => {
          setValue(event.target.value);
          setShowOptions(true);
          setActive(-1);
        }}
        onKeyDown={(event) => {
          if (event.nativeEvent.isComposing || event.keyCode === 229) {
            if (event.key === "Enter") event.preventDefault();
            return;
          }
          if (["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) setActive(-1);
          if (event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) {
            setActive(-1);
            return;
          }
          if (event.key === "Enter" && open && matches[active] && value === event.currentTarget.value) {
            event.preventDefault();
            choose(active);
            return;
          }
          if (event.key === "Escape" && open) {
            event.preventDefault();
            setShowOptions(false);
            setActive(-1);
          }
          if (matches.length && ["ArrowDown", "ArrowUp"].includes(event.key)) {
            event.preventDefault();
            setShowOptions(true);
            setActive(index => {
              if (event.key === "ArrowDown") return (index + 1) % matches.length;
              return index <= 0 ? matches.length - 1 : index - 1;
            });
          }
        }}
        placeholder={activePlaceholder}
        aria-label={placeholder}
        autoComplete="off"
        enterKeyHint="search"
        maxLength={100}
        className="min-h-11 min-w-0 flex-1 bg-transparent px-1 outline-none placeholder:text-[color:var(--muted)]/70"
      />
      {value ? <button type="button" onClick={() => {
        if (suggestions) { setValue(""); setActive(-1); input.current?.focus(); }
        else search("");
      }} className="search-clear" aria-label="清除搜索关键词" disabled={pending}><X size={16} aria-hidden="true" /></button> : null}
      <button type="submit" aria-label={suggestions ? "搜索全部报价" : undefined} className="button-primary tactile shrink-0" disabled={pending}>
        {submitLabel()}
      </button>
      {open && (
        <div className="search-options lg-chrome">
          <LiquidGlassLayers variant="regular" cornerRadius={18} />
          <ul key={term} className="search-options-list" role="listbox" id={id} aria-label="商品建议">
            {matches.map(({ name, brand, slug }, index) => (
              <li key={slug} id={`${id}-${index}`} role="option" aria-selected={active === index}
                onMouseDown={event => event.preventDefault()} onClick={() => choose(index)}>
                <AppMark platform={brand} /><span>{name}</span><ArrowUpRight size={17} aria-hidden="true" />
              </li>
            ))}
          </ul>
        </div>
      )}
    </form>
  );
}
