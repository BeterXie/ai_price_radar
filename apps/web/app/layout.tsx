import type { Metadata } from "next";
import { GeistMono } from "geist/font/mono";
import { GeistSans } from "geist/font/sans";
import "./globals.css";
import "./brands.css";
import "./brand-quotes.css";
import "./directory.css";
import "./home.css";
import "./home-banner.css";
import "./banner-navigation.css";
import "./sponsors.css";
import "./reading.css";
import "./management.css";
import "./motion-glass.css";
import { BRAND, IS_PRIMARY_SITE, SITE_ID } from "@/lib/brands";
import { DEFAULT_META_DESCRIPTION, SEO_TITLE_BRAND } from "@/lib/seo-text";
import { getShellMeta, getShellSettings } from "@/lib/site-shell";
import { BackToTop } from "@/components/back-to-top";
import { SiteHeader } from "@/components/site-header";
import { SiteFooter } from "@/components/site-footer";
import { CommunityPrompts } from "@/components/community-prompts";
import { NewFeatureModal } from "@/components/new-feature-modal";
import { LuckyCouponDrop } from "@/components/lucky-coupon-drop";
import { SiteNoticePrompt } from "@/components/site-notice";
import { ShopRiskModalHost } from "@/components/shop-risk-modal";
import { SiteStructuredData } from "@/components/structured-data";
import { AnalyticsPageBoundary, SiteAnalytics } from "@/components/site-analytics";
import { getSearchEngineVerificationMetadata } from "@/lib/search-engine-verification";
import { SITE_URL } from "@/lib/site";
import { themeInitScript } from "@/lib/theme";
import { bannerNavigationScript } from "@/lib/banner-navigation";
import { version } from "@/package.json";

export async function generateMetadata(): Promise<Metadata> {
  const settings = await getShellSettings().catch(() => null);
  const existingVerification = IS_PRIMARY_SITE ? getSearchEngineVerificationMetadata() : undefined;
  const verification = settings?.configured ? {
    ...(settings.google_verification ? { google: settings.google_verification } : {}),
    other: { ...existingVerification?.other, ...(settings.bing_verification ? { "msvalidate.01": settings.bing_verification } : {}), ...(settings.baidu_verification ? { "baidu-site-verification": settings.baidu_verification } : {}) },
  } : existingVerification;
  return {
    metadataBase: new URL(SITE_URL),
    other: { "application-version": version },
    title: { default: `AI 订阅比价 · ${SEO_TITLE_BRAND}`, template: `%s · ${SEO_TITLE_BRAND}` },
    description: DEFAULT_META_DESCRIPTION,
    openGraph: { siteName: BRAND.name, locale: "zh_CN", type: "website" },
    robots: {
      index: true,
      follow: true,
      googleBot: {
        index: true,
        follow: true,
        "max-video-preview": -1,
        "max-image-preview": "large",
        "max-snippet": -1,
      },
    },
    icons: IS_PRIMARY_SITE ? {
      icon: [
        { url: "/favicon.ico", sizes: "any" },
        { url: "/icon.svg", type: "image/svg+xml" },
        { url: "/icon.png", type: "image/png", sizes: "512x512" },
      ],
      apple: [
        { url: "/apple-icon.png", sizes: "180x180", type: "image/png" },
      ],
      shortcut: "/favicon.ico",
    } : {
      icon: [{ url: `/brands/${SITE_ID}-favicon.ico`, sizes: "any" }, { url: `/brands/${SITE_ID}-32.png`, type: "image/png", sizes: "32x32" }],
      apple: { url: `/brands/${SITE_ID}-180.png`, type: "image/png", sizes: "180x180" },
      shortcut: `/brands/${SITE_ID}-favicon.ico`,
    },
    ...(verification ? { verification } : {}),
  };
}

export default async function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  const meta = await getShellMeta().catch(() => null);
  const settings = await getShellSettings().catch(() => null);
  const advertiseEnabled = Boolean(meta?.advertise_enabled);
  const relayHubEnabled = meta?.relay_hub_enabled !== false;

  return (
    <html lang="zh-CN" data-brand={SITE_ID} data-theme={IS_PRIMARY_SITE ? "light" : undefined} data-scroll-behavior="smooth" suppressHydrationWarning className={`${GeistSans.variable} ${GeistMono.variable}`}>
      <head>
        {IS_PRIMARY_SITE && <script dangerouslySetInnerHTML={{ __html: themeInitScript }} />}
        <script dangerouslySetInnerHTML={{ __html: bannerNavigationScript }} />
      </head>
      <body>
        <SiteStructuredData />
        <SiteAnalytics {...(settings?.configured ? { measurementId: settings.ga_measurement_id, baiduId: settings.baidu_analytics_id } : IS_PRIMARY_SITE ? {} : { measurementId: "", baiduId: "" })} />
        <AnalyticsPageBoundary>
          <a href="#page-content" className="skip-link">跳到主要内容</a>
          <SiteNoticePrompt notice={meta?.site_notice} />
          <SiteHeader advertiseEnabled={advertiseEnabled} relayHubEnabled={relayHubEnabled}>
            <div id="page-content" tabIndex={-1}>{children}</div>
          </SiteHeader>
          <BackToTop />
          <SiteFooter advertiseEnabled={advertiseEnabled} />
          <ShopRiskModalHost showPacket={IS_PRIMARY_SITE && meta?.alipay_packet_enabled} />
          {IS_PRIMARY_SITE && <><CommunityPrompts communityNotice={meta?.community_notice} /><NewFeatureModal /><LuckyCouponDrop /></>}
        </AnalyticsPageBoundary>
      </body>
    </html>
  );
}
