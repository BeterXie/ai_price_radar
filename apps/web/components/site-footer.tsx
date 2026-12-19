import Link from "next/link";
import { BRAND, IS_PRIMARY_SITE } from "@/lib/brands";
import { ArrowSquareOut } from "@phosphor-icons/react/ssr";
import { BUSINESS_EMAIL, GITHUB_REPOSITORY_URL, SUPPORT_AVAILABLE } from "@/lib/community";
import { NEWS_PATH, SKILLS_CATEGORY_HREF, TOOLS_PATH } from "@/lib/mobile-tabbar";
import { BrandFooter } from "./brand-footer";

export function SiteFooter({ advertiseEnabled = false }: { advertiseEnabled?: boolean }) {
  if (!IS_PRIMARY_SITE) return <BrandFooter advertiseEnabled={advertiseEnabled} />;
  const linkGroups = [
    {
      title: "站内浏览",
      links: [["/products", "报价目录"], [TOOLS_PATH, "AI 工具"], [SKILLS_CATEGORY_HREF, "Skills 技能库"], [NEWS_PATH, "AI 资讯与教程"], ["/watchlist", "关注清单"], ["/reports", "价格周报"], ["/guides", "购买指南"]],
    },
    {
      title: "数据与反馈",
      links: [["/methodology", "数据方法"], ["/corrections", "纠错记录"], ["/developers", "开发者接口"], ["/shops/submit", "申请收录"]],
    },
    {
      title: "网站信息",
      links: [
        ["/about", "关于本站"],
        ["/privacy", "隐私政策"],
        ["/terms", "使用条款"],
        ["/security", "安全说明"],
        ...(SUPPORT_AVAILABLE ? [["#support-author", "支持作者"]] : []),
      ],
    },
  ];

  return (
    <footer id="site-footer" className="site-footer">
      <div className="shell footer-main">
        <div className="footer-note">
          <h2>购买前请核对来源页面</h2>
          <p>本站聚合公开报价，不参与交易。价格、库存、交付方式和退款规则以来源页面为准。</p>
          {(GITHUB_REPOSITORY_URL || advertiseEnabled) && (
            <div className="footer-actions">
              {GITHUB_REPOSITORY_URL && (
                <a href={GITHUB_REPOSITORY_URL} target="_blank" rel="noreferrer" className="footer-cta">
                  查看开源仓库 <ArrowSquareOut size={16} aria-hidden />
                </a>
              )}
              {advertiseEnabled && <Link href="/advertise" className="footer-cta">商务合作 / 广告投放</Link>}
            </div>
          )}
          {advertiseEnabled && BUSINESS_EMAIL ? (
            <p className="footer-email">
              商务合作联系邮箱：
              <a href={`mailto:${BUSINESS_EMAIL}`} className="underline hover:text-[color:var(--ink)]">
                {BUSINESS_EMAIL}
              </a>
            </p>
          ) : null}
        </div>
        <nav aria-label="页脚导航">
          {linkGroups.map((group) => (
            <div key={group.title}>
              <h3>{group.title}</h3>
              <ul>
                {group.links.map(([href, label]) => (
                  <li key={href}>{href.startsWith("#") ? <a href={href}>{label}</a> : <Link href={href}>{label}</Link>}</li>
                ))}
              </ul>
            </div>
          ))}
        </nav>
      </div>
      <div className="shell footer-meta">
        <p>{BRAND.name}</p>
        <p>报价取自最近一次采集</p>
      </div>
    </footer>
  );
}
