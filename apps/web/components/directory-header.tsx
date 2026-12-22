"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState, type ReactNode } from "react";
import {
  Bell, BookOpen, CaretDown, ChartLineDown, ChartBar,
  GithubLogo, House, List, Newspaper, Plugs, Sparkle, Star, Storefront, Tag, X,
} from "@phosphor-icons/react";
import { alertView } from "@/lib/alert-report";
import { GITHUB_REPOSITORY_URL } from "@/lib/community";
import { ARTICLES_PATH, COMPARE_PATH, NEWS_PATH, RELAYS_PATH, SHOP_SUBMIT_PATH, TOOLS_PATH } from "@/lib/mobile-tabbar";
import { PRODUCTS_PATH } from "@/lib/catalog";
import { REPORTS_PATH } from "@/lib/weekly-report";
import { ThemeToggle } from "@/components/theme-toggle";
import { LiquidGlassLayers } from "@/components/motion/liquid-glass";

type HeaderProps = {
  pathnameOverride?: string;
  logo: ReactNode;
  account: ReactNode;
  relayHubEnabled: boolean;
  advertiseEnabled: boolean;
  children: ReactNode;
};

export function DirectoryHeader(props: HeaderProps) {
  return <Suspense fallback={<DirectoryHeaderContent {...props} queryString="" />}>
    <DirectoryHeaderQuery {...props} />
  </Suspense>;
}

function DirectoryHeaderQuery(props: HeaderProps) {
  const query = useSearchParams();
  return <DirectoryHeaderContent {...props} queryString={query.toString()} />;
}

function DirectoryHeaderContent({ logo, account, relayHubEnabled, advertiseEnabled, children, queryString, pathnameOverride }: HeaderProps & { queryString: string }) {
  const route = usePathname();
  const pathname = pathnameOverride ?? route;
  const query = new URLSearchParams(queryString);
  const menu = useRef<HTMLDetailsElement>(null);
  const more = useRef<HTMLDetailsElement>(null);
  const theme = useRef<HTMLDetailsElement>(null);
  const isHome = pathname === "/";
  const [guidesOpen, setGuidesOpen] = useState(false);
  const closeMenu = () => {
    if (menu.current) menu.current.open = false;
    if (more.current) more.current.open = false;
    if (theme.current) theme.current.open = false;
  };
  useEffect(closeMenu, [pathname, queryString]);
  useEffect(() => {
    function outside(event: Event) {
      if (!(event.target instanceof Node)) return;
      for (const dropdown of [menu.current, more.current, theme.current]) {
        if (dropdown?.open && !dropdown.contains(event.target)) dropdown.open = false;
      }
    }
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("focusin", outside);
    };
  }, []);

  let current = pathname;
  if (pathname === "/alerts") current = `/alerts?view=${alertView(query.get("view"))}`;
  else if (pathname === "/products" && (query.get("brand") || query.get("platform")) === "中转站") current = "/relays";
  else if (pathname.startsWith("/brands/") || pathname.startsWith("/offers/")) current = "/products";
  else if (pathname === ARTICLES_PATH || pathname.startsWith(ARTICLES_PATH + "/")) current = NEWS_PATH;
  else if (pathname === COMPARE_PATH || pathname.startsWith(COMPARE_PATH + "/")) current = TOOLS_PATH;

  const mainLinks = [
    { href: "/", label: "首页", icon: House },
    { href: PRODUCTS_PATH, label: "报价目录", icon: Tag },
    ...(relayHubEnabled ? [{ href: RELAYS_PATH, label: "中转站", icon: Plugs }] : []),
    { href: TOOLS_PATH, label: "AI 工具", icon: Sparkle },
    { href: NEWS_PATH, label: "AI 资讯与教程", icon: Newspaper },
  ];
  const watchlist = { href: "/watchlist", label: "关注清单", icon: Star };
  const alertLinks = [
    { href: "/alerts?view=drops", label: "降价榜", icon: ChartLineDown },
    { href: "/alerts?view=team", label: "Team 车提醒", icon: Bell },
    { href: REPORTS_PATH, label: "价格周报", icon: ChartBar },
  ];
  const utilityLinks = [
    { href: "/guides", label: "购买指南" },
    { href: "/methodology", label: "数据方法" },
    ...(advertiseEnabled ? [{ href: "/advertise", label: "商务合作" }] : []),
  ];
  const isCurrent = (href: string) => current === href || current.startsWith(href + "/");
  const inGuides = utilityLinks.some(({ href }) => isCurrent(href));
  useEffect(() => { if (inGuides) setGuidesOpen(true); }, [inGuides]);
  function navLink({ href, label, icon: Icon }: typeof mainLinks[number]) {
    return <Link key={href} href={href} prefetch={false} onClick={closeMenu} aria-current={isCurrent(href) ? "page" : undefined}>
      <Icon size={20} weight={isCurrent(href) ? "fill" : "regular"} aria-hidden="true" /><span>{label}</span>
    </Link>;
  }
  const submit = (
    <Link href={SHOP_SUBMIT_PATH} className="directory-submit" onClick={closeMenu} aria-current={isCurrent(SHOP_SUBMIT_PATH) ? "page" : undefined}>
      <Storefront size={20} aria-hidden="true" />申请收录
    </Link>
  );

  const homeNavigation = isHome && (
    <nav className="home-navigation" aria-label="主要导航">
      {[...mainLinks, watchlist].map(({ href, label }) => (
        <Link key={href} href={href} prefetch={false} aria-current={isCurrent(href) ? "page" : undefined}>{label}</Link>
      ))}
      <details ref={more} className="home-more" onKeyDown={event => {
        if (event.key === "Escape" && event.currentTarget.open) {
          closeMenu();
          event.currentTarget.querySelector("summary")?.focus();
        }
      }}>
        <summary>更多<CaretDown size={14} aria-hidden="true" /></summary>
        <div className="home-more-panel lg-chrome" onClick={closeMenu}>
          <LiquidGlassLayers variant="regular" cornerRadius={18} />
          <div className="lg-scroll-body home-more-grid">
            <div>
              <span className="directory-group-title">价格追踪</span>
              {alertLinks.map(navLink)}
            </div>
            <div>
              <span className="directory-group-title">指南与更多</span>
              {utilityLinks.map(({ href, label }) => (
                <Link key={href} href={href} prefetch={false}>{label}</Link>
              ))}
            </div>
          </div>
        </div>
      </details>
    </nav>
  );

  const renderNavigation = (scope: "desktop" | "mobile") => {
    const guidesPanelId = `directory-guides-panel-${scope}`;
    return <>
      <nav className="directory-main-links" aria-label="主要导航">
        {mainLinks.map(navLink)}
      </nav>
      <nav aria-label="价格追踪">
        <span className="directory-group-title">价格追踪</span>
        {navLink(watchlist)}
        {alertLinks.map(navLink)}
      </nav>
      <span className="directory-group-title directory-guide-title">资源</span>
      <div
        className="directory-guides"
        data-open={guidesOpen ? "true" : "false"}
        onKeyDown={(event) => {
          if (event.key !== "Escape" || !guidesOpen) return;
          event.stopPropagation();
          setGuidesOpen(false);
          event.currentTarget.querySelector("button")?.focus();
        }}
      >
        <button
          type="button"
          className="bencho-accordion-trigger flex w-full items-center gap-3 min-h-[42px] px-3 py-2 rounded-[11px] text-[0.9375rem] font-medium hover:bg-[color:var(--subtle)] transition-colors"
          aria-expanded={guidesOpen}
          aria-controls={guidesPanelId}
          onClick={() => setGuidesOpen((open) => !open)}
        >
          <BookOpen size={20} className="text-[color:var(--muted)]" aria-hidden="true" />
          <span>指南与更多</span>
          <CaretDown size={14} className="bencho-accordion-chevron ml-auto text-[color:var(--muted)]" aria-hidden="true" />
        </button>
        <div id={guidesPanelId} className="bencho-accordion" data-open={guidesOpen ? "true" : "false"} inert={!guidesOpen || undefined}>
          <div className="bencho-accordion-inner">
            <nav aria-label="指南与更多" onClick={closeMenu}>
              {utilityLinks.map(({ href, label }, index) => (
                <Link
                  key={href}
                  href={href}
                  prefetch={false}
                  className="bencho-accordion-item"
                  style={{ "--i": index } as React.CSSProperties}
                  aria-current={isCurrent(href) ? "page" : undefined}
                >
                  {label}
                </Link>
              ))}
            </nav>
          </div>
        </div>
      </div>
      {submit}
    </>;
  };

  return <>
    <header className="directory-header" data-home={isHome || undefined}>
      <span className="directory-header-bg" aria-hidden="true" />
      {logo}
      <div className="directory-desktop-nav">{homeNavigation || renderNavigation("desktop")}</div>
      {isHome && submit}
      <Link
        href={SHOP_SUBMIT_PATH}
        prefetch={false}
        className="directory-mobile-submit"
        aria-label="申请收录"
        aria-current={isCurrent(SHOP_SUBMIT_PATH) ? "page" : undefined}
      >
        <Storefront size={15} aria-hidden="true" />
        <span>收录</span>
      </Link>
      <div className="directory-utilities">
        <div className="directory-account">
          {account}
          <a href={GITHUB_REPOSITORY_URL || "https://github.com/BeterXie/ai_price_radar"} target="_blank" rel="noreferrer" aria-label="GitHub 开源项目"><GithubLogo size={19} aria-hidden="true" /></a>
        </div>
        <ThemeToggle menu={theme} />
      </div>
      <details className="directory-mobile-menu" ref={menu} onKeyDown={(event) => {
        if (event.key === "Escape" && menu.current?.open) {
          closeMenu();
          menu.current.querySelector("summary")?.focus();
        }
      }}>
        <summary aria-label="站点导航"><List size={22} /><X size={22} /></summary>
        <div className="lg-chrome">
          <LiquidGlassLayers variant="regular" cornerRadius={18} />
          <div className="lg-scroll-body">{renderNavigation("mobile")}</div>
        </div>
      </details>
    </header>
    {children}
  </>;
}
