"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState, type ReactNode } from "react";
import {
  ArrowsDownUp, Bell, BookOpen, CaretDown, ChartLineDown, ChartBar,
  Flask, GithubLogo, House, List, Plugs, Star, Storefront, Toolbox, X,
} from "@phosphor-icons/react";
import { alertView } from "@/lib/alert-report";
import { GITHUB_REPOSITORY_URL } from "@/lib/community";
import { COST_CALCULATOR_PATH } from "@/lib/cost-calculator";
import { RELAYS_PATH, SHOP_SUBMIT_PATH, SKILLS_PATH, TOTP_TOOL_PATH } from "@/lib/mobile-tabbar";
import { PRODUCTS_PATH } from "@/lib/catalog";
import { REPORTS_PATH } from "@/lib/weekly-report";
import { ThemeToggle } from "@/components/theme-toggle";

type HeaderProps = {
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

function DirectoryHeaderContent({ logo, account, relayHubEnabled, advertiseEnabled, children, queryString }: HeaderProps & { queryString: string }) {
  const pathname = usePathname();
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

  const mainLinks = [
    { href: "/", label: "首页", icon: House },
    { href: PRODUCTS_PATH, label: "报价目录", icon: ArrowsDownUp },
    ...(relayHubEnabled ? [{ href: RELAYS_PATH, label: "中转站", icon: Plugs }] : []),
    { href: "/watchlist", label: "关注清单", icon: Star },
  ];
  const alertLinks = [
    { href: "/alerts?view=drops", label: "降价榜", icon: ChartLineDown },
    { href: "/alerts?view=team", label: "Team 车提醒", icon: Bell },
    { href: REPORTS_PATH, label: "价格周报", icon: ChartBar },
  ];
  const exploreLinks = [
    { href: SKILLS_PATH, label: "技能与实验室", icon: Flask },
    { href: "/tools", label: "实用工具", icon: Toolbox },
  ];
  const utilityLinks = [
    { href: TOTP_TOOL_PATH, label: "2FA 验证器" },
    { href: "/compare", label: "模型对比" },
    { href: COST_CALCULATOR_PATH, label: "订阅 vs API 计算器" },
    { href: "/guides", label: "购买指南" },
    { href: "/methodology", label: "数据方法" },
    ...(advertiseEnabled ? [{ href: "/advertise", label: "商务合作" }] : []),
  ];
  const hasUtilityPage = utilityLinks.some(({ href }) => current === href || current.startsWith(href + "/"));
  const isCurrent = (href: string) => current === href || ((href !== "/tools" || !hasUtilityPage) && current.startsWith(href + "/"));
  const inGuides = utilityLinks.some(({ href }) => isCurrent(href));
  useEffect(() => { if (inGuides) setGuidesOpen(true); }, [inGuides]);
  function navLink({ href, label, icon: Icon }: typeof mainLinks[number]) {
    return <Link key={href} href={href} prefetch={false} aria-current={isCurrent(href) ? "page" : undefined}>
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
      {[...mainLinks, ...exploreLinks].map(({ href, label }) => (
        <Link key={href} href={href} prefetch={false} aria-current={isCurrent(href) ? "page" : undefined}>{label}</Link>
      ))}
      <details ref={more} className="home-more" onKeyDown={event => {
        if (event.key === "Escape" && event.currentTarget.open) {
          closeMenu();
          event.currentTarget.querySelector("summary")?.focus();
        }
      }}>
        <summary>更多<CaretDown size={14} aria-hidden="true" /></summary>
        <div className="home-more-panel" onClick={closeMenu}>
          <div>
            <span className="directory-group-title">价格动态</span>
            {alertLinks.map(navLink)}
          </div>
          <div>
            <span className="directory-group-title">指南与工具</span>
            {utilityLinks.map(({ href, label }) => (
              <Link key={href} href={href} prefetch={false}>{label}</Link>
            ))}
          </div>
        </div>
      </details>
    </nav>
  );

  const navigation = <>
    <nav className="directory-main-links" aria-label="主要导航" onClick={closeMenu}>{mainLinks.map(navLink)}</nav>
    <nav aria-label="价格动态" onClick={closeMenu}>
      <span className="directory-group-title">价格动态</span>
      {alertLinks.map(navLink)}
    </nav>
    <nav aria-label="探索" onClick={closeMenu}>
      <span className="directory-group-title">探索</span>
      {exploreLinks.map(navLink)}
    </nav>
    <details className="directory-guides" open={guidesOpen}
      onKeyDown={(event) => {
        if (event.key !== "Escape" || !guidesOpen) return;
        event.stopPropagation();
        setGuidesOpen(false);
        event.currentTarget.querySelector("summary")?.focus();
      }}>
      <summary onClick={(event) => {
        event.preventDefault();
        setGuidesOpen((open) => !open);
      }}><BookOpen size={20} aria-hidden="true" />指南与更多<CaretDown size={14} aria-hidden="true" /></summary>
      <nav aria-label="指南与工具" onClick={closeMenu}>
        {utilityLinks.map(({ href, label }) => (
          <Link key={href} href={href} prefetch={false} aria-current={isCurrent(href) ? "page" : undefined}>{label}</Link>
        ))}
      </nav>
    </details>
    {submit}
  </>;

  return <>
    <header className="directory-header" data-home={isHome || undefined}>
      {logo}
      <div className="directory-desktop-nav">{homeNavigation || navigation}</div>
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
        <div>{navigation}</div>
      </details>
    </header>
    {children}
  </>;
}
