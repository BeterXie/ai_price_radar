"use client";

import Image from "next/image";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { CaretDown, GithubLogo, List, Storefront, Tag, User, X } from "@phosphor-icons/react";
import { PlatformIcon } from "@/components/platform-icon";
import { fetchAuthMe, AUTH_CHANGE_EVENT } from "@/lib/auth-client";
import type { AuthSessionState } from "@/lib/types";
import { initUserHeartbeat } from "@/lib/analytics";
import { LoginModal } from "@/components/login-modal";
import { brandCatalogPath } from "@/lib/catalog";
import { BRAND, IS_PRIMARY_SITE } from "@/lib/brands";
import { BrandHeader } from "@/components/brand-header";
import { DirectoryHeader } from "@/components/directory-header";
import { ThemeToggle } from "@/components/theme-toggle";
import { COST_CALCULATOR_PATH } from "@/lib/cost-calculator";
import { ACCOUNT_PATH, RELAYS_PATH, SHOP_SUBMIT_PATH, SKILLS_PATH, TOTP_TOOL_PATH } from "@/lib/mobile-tabbar";
import { PRODUCTS_PATH } from "@/lib/catalog";
import { REPORTS_PATH } from "@/lib/weekly-report";
import { MobileTabBar } from "@/components/mobile-tab-bar";
import { migrateAnonymousWatchlistToCloud } from "@/components/watch-button";

const brandLinks = ["OpenAI", "Claude", "Gemini", "Grok", "X"];

function current(pathname: string, href: string) {
  return href === "/" ? pathname === href : pathname === href || pathname.startsWith(`${href}/`);
}

export function SiteHeader({ advertiseEnabled = false, relayHubEnabled = true }: { advertiseEnabled?: boolean; relayHubEnabled?: boolean }) {
  const pathname = usePathname();
  const menuRef = useRef<HTMLDetailsElement>(null);
  const helpRef = useRef<HTMLDetailsElement>(null);
  const [session, setSession] = useState<AuthSessionState | null>(null);
  const [showLoginModal, setShowLoginModal] = useState(false);

  const navLinks = [
    { href: PRODUCTS_PATH, label: "AI账号报价" },
    ...(relayHubEnabled ? [{ href: RELAYS_PATH, label: "API中转站" }] : []),
    ...(IS_PRIMARY_SITE ? [{ href: SKILLS_PATH, label: "技能与实验室" }] : [{ href: "/articles", label: "文章" }]),
  ];
  const helpLinks = [
    ...(IS_PRIMARY_SITE ? [{ href: TOTP_TOOL_PATH, label: "2FA 验证器" }] : []),
    { href: "/compare", label: "模型对比" },
    { href: COST_CALCULATOR_PATH, label: "订阅 vs API 计算器" },
    { href: REPORTS_PATH, label: "价格周报" },
    ...(IS_PRIMARY_SITE ? [{ href: "/guides", label: "购买指南" }] : []),
    { href: "/methodology", label: "数据方法" },
  ];
  const alertLinks = [
    { href: "/alerts?view=drops", label: "降价榜" },
    { href: "/alerts?view=team", label: "Team 车提醒" },
  ];

  useEffect(() => {
    const dismiss = (event: MouseEvent | KeyboardEvent) => {
      if (!helpRef.current?.open) return;
      if (event instanceof KeyboardEvent) {
        if (event.key !== "Escape") return;
        if (helpRef.current.contains(document.activeElement)) helpRef.current.querySelector("summary")?.focus();
      } else if (event.target instanceof Node && helpRef.current.contains(event.target)) return;
      helpRef.current.open = false;
    };
    document.addEventListener("click", dismiss);
    document.addEventListener("keydown", dismiss);
    return () => { document.removeEventListener("click", dismiss); document.removeEventListener("keydown", dismiss); };
  }, []);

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

  const closeMenu = () => {
    if (menuRef.current) menuRef.current.open = false;
    if (helpRef.current) helpRef.current.open = false;
  };
  const handleLoginSuccess = (nextSession: AuthSessionState) => {
    setSession(nextSession);
    if (nextSession.authenticated) {
      migrateAnonymousWatchlistToCloud().catch(() => {});
    }
  };
  if (!IS_PRIMARY_SITE || pathname !== "/") {
    const Header = IS_PRIMARY_SITE ? DirectoryHeader : BrandHeader;
    const account = session === null ? (
        <span className="header-account-pending" aria-label="正在读取账户状态" aria-busy="true">
          <User size={18} aria-hidden="true" />
          <span className="header-account-skeleton" aria-hidden="true" />
        </span>
      )
      : session.authenticated && session.user
        ? <Link href="/account" aria-current={pathname === "/account" ? "page" : undefined}><User size={18} /><span data-clarity-mask="true">{session.user.nickname || "个人中心"}</span></Link>
        : <button type="button" onClick={() => setShowLoginModal(true)}><User size={18} />登录</button>;
    return (
      <>
        <Header relayHubEnabled={relayHubEnabled} advertiseEnabled={advertiseEnabled} account={account}>
          <LoginModal isOpen={showLoginModal} onClose={() => setShowLoginModal(false)} onSuccess={handleLoginSuccess} />
        </Header>
        {IS_PRIMARY_SITE ? <MobileTabBar relayHubEnabled={relayHubEnabled} authenticated={isAuthenticated} /> : null}
      </>
    );
  }
  return (
    <>
    <header className="app-header sticky top-0 z-50">
      <div className="shell header-layout">
        <Link href="/" aria-current={pathname === "/" ? "page" : undefined} className="group flex min-w-0 items-center gap-2.5">
          {IS_PRIMARY_SITE ? <Image
            src="/brand/logo-icon.png"
            alt="AI Price Memory"
            width={36}
            height={36}
            priority
            unoptimized
            className="h-9 w-9 shrink-0 object-contain transition-transform group-hover:scale-105"
          /> : <span className="brand-monogram" aria-hidden="true">{BRAND.mark}</span>}
          <span className="min-w-0">
            <span className="brand-wordmark block truncate font-semibold tracking-[-0.035em]">{BRAND.wordmark}</span>
            {IS_PRIMARY_SITE && <span className="hidden text-[11px] font-medium text-[color:var(--muted)] sm:block">{BRAND.tagline}</span>}
          </span>
        </Link>

        <nav aria-label="主要导航" className="hidden items-center gap-1 rounded-[14px] border border-[color:var(--line)] bg-[color:var(--panel)]/72 p-1 shadow-[0_8px_28px_rgba(18,19,15,.05)] xl:flex">
          {navLinks.map((item) => (
            <Link key={item.href} href={item.href} aria-current={current(pathname, item.href) ? "page" : undefined} className="nav-link">
              {item.label}
            </Link>
          ))}
        </nav>

        <div className="header-actions flex shrink-0 items-center gap-2">
          <nav aria-label="榜单与指南" className="header-help-nav hidden items-center xl:flex">
            {alertLinks.map((item) => <Link key={item.href} href={item.href} className="nav-link">{item.label}</Link>)}
            <details ref={helpRef} className="header-guide-menu">
              <summary className="nav-link">指南与工具 <CaretDown size={13} aria-hidden="true" /></summary>
              <div className="header-guide-panel">
                {helpLinks.map((item) => <Link key={item.href} href={item.href} onClick={closeMenu} aria-current={current(pathname, item.href) ? "page" : undefined} className="nav-link">{item.label}</Link>)}
              </div>
            </details>
          </nav>
          <Link href={SHOP_SUBMIT_PATH} aria-label="申请收录" aria-current={current(pathname, SHOP_SUBMIT_PATH) ? "page" : undefined} className="header-action header-action-submit">
            <Storefront size={18} aria-hidden="true" />
            <span className="submit-label-full">申请收录</span>
            <span className="submit-label-short">收录</span>
          </Link>
          {session === null ? (
            <span className="header-action header-action-account header-account-pending" aria-label="正在读取账户状态" aria-busy="true">
              <User size={18} aria-hidden="true" />
              <span className="header-account-skeleton" aria-hidden="true" />
            </span>
          ) : session.authenticated && session.user ? (
            <Link href="/account" aria-current={current(pathname, "/account") ? "page" : undefined} className="header-action header-action-account header-action-user">
              <User size={18} />
              <span data-clarity-mask="true" className="max-w-[70px] truncate">{session.user.nickname || "个人中心"}</span>
            </Link>
          ) : (
            <button type="button" onClick={() => setShowLoginModal(true)} className="header-action header-action-account header-action-login">
              <User size={18} />登录
            </button>
          )}
          <a href="https://github.com/BeterXie/ai_price_radar" target="_blank" rel="noreferrer" aria-label="在 GitHub 查看 AI Price Memory 开源项目" title="GitHub 开源项目" className="github-action grid h-10 w-10 shrink-0 place-items-center rounded-[11px] text-white">
            <GithubLogo size={20} weight="fill" />
          </a>

          <details ref={menuRef} className="header-mobile-menu group relative xl:hidden">
            <summary className="grid h-10 w-10 cursor-pointer list-none place-items-center rounded-[11px] border border-[color:var(--line-strong)] bg-[color:var(--panel)]/86 [&::-webkit-details-marker]:hidden" aria-label="打开站点导航">
              <List className="group-open:hidden" size={21} />
              <X className="hidden group-open:block" size={21} />
            </summary>
            <div className="mobile-nav-panel">
              <nav aria-label="移动端导航" className="grid p-2">
                <div className="mobile-nav-tab-dup grid">
                  {session === null ? (
                    <span className="nav-link flex min-h-11 items-center gap-1.5 text-[color:var(--muted)]" aria-live="polite">
                      <User size={17} />账户状态加载中
                    </span>
                  ) : session.authenticated && session.user ? (
                    <Link href={ACCOUNT_PATH} onClick={closeMenu} aria-current={current(pathname, ACCOUNT_PATH) ? "page" : undefined} className="nav-link flex min-h-11">
                      <User size={17} />个人中心 · <span data-clarity-mask="true">{session.user.nickname || "我的账号"}</span>
                    </Link>
                  ) : (
                    <button type="button" onClick={() => { closeMenu(); setShowLoginModal(true); }} className="nav-link flex min-h-11 w-full text-left items-center gap-1.5">
                      <User size={17} />登录 / 注册
                    </button>
                  )}
                  <span className="mx-2 my-1 h-px bg-[color:var(--line)]" aria-hidden="true" />
                  {navLinks.map((item) => (
                    <Link key={item.href} href={item.href} onClick={closeMenu} aria-current={current(pathname, item.href) ? "page" : undefined} className="nav-link flex min-h-11">
                      {item.label}
                    </Link>
                  ))}
                  <span className="mx-2 my-1 h-px bg-[color:var(--line)]" aria-hidden="true" />
                </div>
                {alertLinks.map((item) => <Link key={item.href} href={item.href} onClick={closeMenu} className="nav-link flex min-h-11">{item.label}</Link>)}
                <details className="mobile-guide-menu">
                  <summary className="nav-link flex min-h-11">指南与工具 <CaretDown size={14} aria-hidden="true" /></summary>
                  <div>{helpLinks.map((item) => <Link key={item.href} href={item.href} onClick={closeMenu} aria-current={current(pathname, item.href) ? "page" : undefined} className="nav-link flex min-h-11">{item.label}</Link>)}</div>
                </details>
                <Link href={SHOP_SUBMIT_PATH} onClick={closeMenu} aria-current={current(pathname, SHOP_SUBMIT_PATH) ? "page" : undefined} className="nav-link flex min-h-11"><Storefront size={17} />申请收录</Link>
                {advertiseEnabled ? (
                  <Link href="/advertise" onClick={closeMenu} aria-current={current(pathname, "/advertise") ? "page" : undefined} className="nav-link flex min-h-11"><Tag size={17} />商务合作</Link>
                ) : null}
              </nav>
              <div className="border-t border-[color:var(--line)] p-3">
                <p className="px-2 text-[11px] font-semibold tracking-[.06em] text-[color:var(--muted)]">按品牌查看报价</p>
                <div className="mt-2 grid grid-cols-2 gap-1">
                  {brandLinks.map((brand) => (
                    <Link key={brand} prefetch={false} href={brandCatalogPath(brand)} onClick={closeMenu} className="nav-link flex min-h-11">
                      <PlatformIcon platform={brand} size={15} />{brand}
                    </Link>
                  ))}
                </div>
              </div>
            </div>
          </details>
          <ThemeToggle />
        </div>
      </div>
      <LoginModal
        isOpen={showLoginModal}
        onClose={() => setShowLoginModal(false)}
        onSuccess={handleLoginSuccess}
      />
    </header>
    {IS_PRIMARY_SITE ? <MobileTabBar relayHubEnabled={relayHubEnabled} authenticated={isAuthenticated} /> : null}
    </>
  );
}
