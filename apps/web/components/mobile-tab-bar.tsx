"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { ArrowsDownUp, Flask, House, Plugs, User, Wrench } from "@phosphor-icons/react";
import { activeMobileTab, getMobileTabs, type MobileTabId } from "@/lib/mobile-tabbar";

type MobileTabBarProps = {
  relayHubEnabled?: boolean;
  authenticated?: boolean;
};

const TAB_ICONS: Record<MobileTabId, typeof ArrowsDownUp> = {
  home: House,
  quotes: ArrowsDownUp,
  relays: Plugs,
  lab: Flask,
  tools: Wrench,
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
}: MobileTabBarProps & { queryString?: string; pathnameOverride?: string }) {
  const hookPathname = usePathname();
  const pathname = pathnameOverride ?? hookPathname;
  const active = activeMobileTab(pathname, queryString, relayHubEnabled);
  const tabs = getMobileTabs(relayHubEnabled, active);

  return (
    <nav className="mobile-tab-bar" aria-label="底部主导航">
      {tabs.map((tab) => {
        const Icon = TAB_ICONS[tab.id];
        const isActive = active === tab.id;
        return (
          <Link
            key={tab.id}
            href={tab.href}
            prefetch={false}
            aria-current={isActive ? "page" : undefined}
            className="mobile-tab-item"
          >
            <span className="mobile-tab-icon">
              <Icon size={20} weight={isActive ? "bold" : "regular"} aria-hidden="true" />
              {tab.id === "account" && authenticated ? (
                <span className="mobile-tab-auth-dot" aria-hidden="true" />
              ) : null}
            </span>
            <span className="mobile-tab-label">{tab.label}</span>
          </Link>
        );
      })}
    </nav>
  );
}
