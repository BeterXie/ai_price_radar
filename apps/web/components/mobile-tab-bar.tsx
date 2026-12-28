"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useId, useRef, useState } from "react";
import { CaretRight, House, Newspaper, Plugs, Sparkle, SquaresFour, Tag, User, X } from "@phosphor-icons/react";
import { LiquidGlassLayers } from "@/components/motion/liquid-glass";
import { SlidingThumb } from "@/components/motion/sliding-segments";
import { activeMobileTab, getMobileTabs, MOBILE_MORE_LINKS, type MobileTabId } from "@/lib/mobile-tabbar";
import { trackButtonClick } from "@/lib/analytics";

type MobileTabBarProps = {
  pathnameOverride?: string;
  relayHubEnabled?: boolean;
  authenticated?: boolean;
};

const TAB_ICONS: Record<MobileTabId, typeof Tag> = {
  home: House,
  quotes: Tag,
  relays: Plugs,
  news: Newspaper,
  tools: Sparkle,
  account: User,
};

export function MobileTabBar(props: MobileTabBarProps) {
  return (
    <Suspense fallback={<MobileTabBarContent {...props} queryString="" />}>
      <MobileTabBarWithQuery {...props} />
    </Suspense>
  );
}

function MobileTabBarWithQuery(props: MobileTabBarProps) {
  const query = useSearchParams();
  return <MobileTabBarContent {...props} queryString={query.toString()} />;
}

export function MobileTabBarContent({
  relayHubEnabled = true,
  authenticated = false,
  queryString = "",
  pathnameOverride,
}: MobileTabBarProps & { queryString?: string }) {
  const hookPathname = usePathname();
  const pathname = pathnameOverride ?? hookPathname;
  const active = activeMobileTab(pathname, queryString, relayHubEnabled);
  const tabs = getMobileTabs(relayHubEnabled, active);
  const moreDialog = useRef<HTMLDialogElement>(null);
  const dialogId = useId();
  const [moreOpen, setMoreOpen] = useState(false);
  const inMore = active === "tools" || active === "news" || active === "account";
  const closeMore = () => {
    moreDialog.current?.close();
    setMoreOpen(false);
  };
  useEffect(closeMore, [pathname, queryString]);
  useEffect(() => {
    const mobile = window.matchMedia("(max-width: 960px) and (min-height: 461px)");
    const onResize = () => { if (!mobile.matches) closeMore(); };
    mobile.addEventListener("change", onResize);
    return () => mobile.removeEventListener("change", onResize);
  }, []);

  const trackNavigation = (id: string, href: string, label: string, placement: string) => {
    void trackButtonClick("导航入口", `${placement}-${id}`, { destination: href, label, placement });
  };

  return (
    <>
    <nav className="mobile-tab-bar" aria-label="底部主导航">
      <LiquidGlassLayers variant="compact" cornerRadius={36} displacementScale={22} aberrationIntensity={1.1} />
      <SlidingThumb activeKey={moreOpen || inMore ? "more" : active} className="mobile-tab-lens" insetY={4} />
      {tabs.map((tab) => {
        if (tab.id === "more") return (
          <button key={tab.id} type="button" className="mobile-tab-item"
            aria-haspopup="dialog" aria-expanded={moreOpen} aria-controls={dialogId}
            data-active={moreOpen || inMore ? "true" : undefined}
            onClick={() => {
              moreDialog.current?.showModal();
              setMoreOpen(true);
            }}>
            <span className="mobile-tab-icon"><SquaresFour size={20} weight={moreOpen || inMore ? "bold" : "regular"} aria-hidden="true" /></span>
            <span className="mobile-tab-label">更多</span>
          </button>
        );
        const Icon = TAB_ICONS[tab.id];
        const isActive = active === tab.id;
        return (
          <Link
            key={tab.id}
            href={tab.href}
            prefetch={false}
            aria-current={isActive && !moreOpen ? "page" : undefined}
            className={`mobile-tab-item${tab.id === "relays" ? " mobile-tab-service" : ""}`}
            onClick={() => trackNavigation(tab.id, tab.href, tab.label, "mobile_tab")}
          >
            <span className="mobile-tab-icon">
              <Icon size={20} weight={isActive ? "bold" : "regular"} aria-hidden="true" />
            </span>
            <span className="mobile-tab-label">{tab.label}</span>
          </Link>
        );
      })}
    </nav>
    <dialog ref={moreDialog} id={dialogId} className="mobile-more-panel"
      aria-labelledby={`${dialogId}-title`} onClose={() => setMoreOpen(false)}
      onCancel={() => setMoreOpen(false)}
      onClick={(event) => { if (event.target === event.currentTarget) closeMore(); }}>
      <LiquidGlassLayers variant="dialog" cornerRadius={26} interactive={moreOpen} />
      <div className="mobile-more-content lg-scroll-body">
        <header className="mobile-more-heading">
          <h2 id={`${dialogId}-title`}>更多</h2>
          <button type="button" aria-label="关闭更多导航" onClick={closeMore}><X size={20} aria-hidden="true" /></button>
        </header>
        <nav aria-label="工具、资讯与个人中心" className="mobile-more-links">
          {MOBILE_MORE_LINKS.map((item) => {
            const Icon = TAB_ICONS[item.id];
            return <Link key={item.id} href={item.href} prefetch={false}
              className={item.id === "account" ? "mobile-more-account" : undefined}
              aria-current={active === item.id ? "page" : undefined}
              onClick={() => {
                closeMore();
                trackNavigation(item.id, item.href, item.label, "mobile_more");
              }}>
              <span className="mobile-more-icon"><Icon size={23} aria-hidden="true" />
                {item.id === "account" && authenticated ? <span className="mobile-tab-auth-dot" aria-hidden="true" /> : null}
              </span>
              <span>{item.label}</span><CaretRight size={17} aria-hidden="true" />
            </Link>;
          })}
        </nav>
      </div>
    </dialog>
    </>
  );
}
