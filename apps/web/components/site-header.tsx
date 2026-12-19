"use client";

import Image from "next/image";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { User } from "@phosphor-icons/react";
import { fetchAuthMe, AUTH_CHANGE_EVENT } from "@/lib/auth-client";
import type { AuthSessionState } from "@/lib/types";
import { initUserHeartbeat } from "@/lib/analytics";
import { LoginModal } from "@/components/login-modal";
import { BRAND, IS_PRIMARY_SITE } from "@/lib/brands";
import { BrandHeader } from "@/components/brand-header";
import { DirectoryHeader } from "@/components/directory-header";
import { MobileTabBar } from "@/components/mobile-tab-bar";
import { SkillNavigation } from "@/components/skills/skill-navigation";
import { SKILLS_PATH } from "@/lib/mobile-tabbar";
import { migrateAnonymousWatchlistToCloud } from "@/components/watch-button";

export function SiteHeader({ advertiseEnabled = false, relayHubEnabled = true, children }: { advertiseEnabled?: boolean; relayHubEnabled?: boolean; children?: ReactNode }) {
  const pathname = usePathname();
  const [skillPath, setSkillPath] = useState<string | null>(null);
  const pathnameOverride = skillPath && skillPath === pathname ? SKILLS_PATH : undefined;
  const [session, setSession] = useState<AuthSessionState | null>(null);
  const [showLoginModal, setShowLoginModal] = useState(false);

  // Load the session from any login entry point (header modal, account page,
  // QQ callback). AUTH_CHANGE_EVENT is dispatched by auth-client on every
  // successful login/logout so the header never shows a stale "登录" button.
  useEffect(() => {
    let cancelled = false;

    const load = () => {
      fetchAuthMe()
        .then((s) => {
          if (!cancelled) setSession(s);
        })
        .catch(() => {
          // Keep the last confirmed session. A network failure is not logout.
        });
    };

    load();
    window.addEventListener(AUTH_CHANGE_EVENT, load);
    return () => {
      cancelled = true;
      window.removeEventListener(AUTH_CHANGE_EVENT, load);
    };
  }, []);

  // Heartbeat runs in its own effect keyed to the authentication state, so it
  // is always torn down when the user logs out or the header unmounts.
  const isAuthenticated = Boolean(session?.authenticated);
  useEffect(() => {
    if (!isAuthenticated) return;
    let mounted = true;
    let stopHeartbeat: (() => void) | undefined;
    // Defer one tick so a login that happens during unmount cannot start an
    // orphaned timer (React Strict Mode double-invokes effects as well).
    const handle = window.setTimeout(() => {
      if (mounted) stopHeartbeat = initUserHeartbeat();
    }, 0);
    return () => {
      mounted = false;
      window.clearTimeout(handle);
      stopHeartbeat?.();
    };
  }, [isAuthenticated]);

  const handleLoginSuccess = (nextSession: AuthSessionState) => {
    setSession(nextSession);
    if (nextSession.authenticated && nextSession.user) {
      migrateAnonymousWatchlistToCloud(nextSession.user.id).catch(() => {});
    }
  };
  const account = session === null ? (
    <span className="header-account-pending" aria-label="正在读取账户状态" aria-busy="true">
      <User size={18} aria-hidden="true" />
      <span className="header-account-skeleton" aria-hidden="true" />
    </span>
  ) : session.authenticated && session.user ? (
    <Link href="/account" aria-current={pathname === "/account" ? "page" : undefined}>
      <User size={18} aria-hidden="true" /><span data-clarity-mask="true">{session.user.nickname || "个人中心"}</span>
    </Link>
  ) : (
    <button type="button" onClick={() => setShowLoginModal(true)}><User size={18} aria-hidden="true" />登录</button>
  );
  const login = <LoginModal isOpen={showLoginModal} onClose={() => setShowLoginModal(false)} onSuccess={handleLoginSuccess} />;
  const props = { relayHubEnabled, advertiseEnabled, account };

  if (!IS_PRIMARY_SITE) return <><BrandHeader {...props}>{login}</BrandHeader>{children}</>;

  return (
    <>
      <DirectoryHeader {...props} pathnameOverride={pathnameOverride} logo={
        <Link href="/" className="directory-logo" aria-label={BRAND.name + " 首页"}>
          <Image src="/brand/logo-icon.png" alt="" width={34} height={34} priority unoptimized />
          <span>{BRAND.wordmark}</span>
        </Link>
      }>{login}</DirectoryHeader>
      <MobileTabBar relayHubEnabled={relayHubEnabled} authenticated={isAuthenticated} pathnameOverride={pathnameOverride} />
      <SkillNavigation.Provider value={setSkillPath}>{children}</SkillNavigation.Provider>
    </>
  );
}
