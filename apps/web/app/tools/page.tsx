import type { Metadata } from "next";
import Link from "next/link";
import {
  CaretRight,
  Bell,
  BookOpenText,
  Calculator,
  ChartLineDown,
  Code,
  Info,
  Key,
  Newspaper,
  Scales,
  Tag,
} from "@phosphor-icons/react/ssr";
import { InfoPage } from "@/components/page-shell";
import { GuideJsonLd } from "@/components/guides/guide-json-ld";
import { breadcrumbJsonLd } from "@/app/guides/_shared";
import { IS_PRIMARY_SITE } from "@/lib/brands";
import { COST_CALCULATOR_PATH } from "@/lib/cost-calculator";
import {
  ADVERTISE_PATH,
  ALERTS_PATH,
  ARTICLES_PATH,
  COMPARE_PATH,
  GUIDES_PATH,
  JSON_TO_COCKPIT_PATH,
  METHODOLOGY_PATH,
  SKILLS_CATEGORY_HREF,
  TOOLS_PATH,
  TOTP_TOOL_PATH,
} from "@/lib/mobile-tabbar";
import { REPORTS_PATH } from "@/lib/weekly-report";
import { getShellMeta } from "@/lib/site-shell";
import { ContentIndex, type ContentParams } from "@/components/skills/content-index";
import { normalizeToolScope, toolScopeFromFilter } from "@/lib/ai-tools";
import { AiToolDirectory } from "./ai-tool-directory";
import "./tools.css";

type SearchParams = Promise<ContentParams>;
export async function generateMetadata({ searchParams }: { searchParams: SearchParams }): Promise<Metadata> {
  const params = await searchParams;
  const skills = Array.isArray(params.category) ? params.category.at(-1) === "skills" : params.category === "skills";
  const hasExtraFilters = Object.keys(params).some(key => key !== "category");
  if (IS_PRIMARY_SITE && skills) return {
    title: "Skills 技能库｜AI 工具",
    description: "在 AI 工具分类中浏览社区 Skills，按关键词查找安装方式、适用模型和使用示例。",
    alternates: { canonical: SKILLS_CATEGORY_HREF },
    robots: { index: !hasExtraFilters, follow: true },
  };
  return {
    title: IS_PRIMARY_SITE ? "AI 工具导航与订阅比价" : "实用工具与指南",
    description: IS_PRIMARY_SITE
      ? "按用途查找 AI 对话、编程、图像、影音、写作和研究工具，直达官网或对比订阅报价。另有 2FA 验证器、订阅与 API 成本计算器、模型对比和价格周报。"
      : "一站式聚合在线 2FA 验证器、订阅 vs API 月费计算器、AI 模型对比、降价榜、Team 车提醒、每周价格周报与购买避坑指南。",
    alternates: { canonical: TOOLS_PATH },
    robots: { index: Object.keys(params).length === 0, follow: true },
  };
}

type ToolLinkItem = {
  href: string;
  title: string;
  summary: string;
  icon: typeof Key;
};

type ToolSection = {
  id: string;
  heading: string;
  items: ToolLinkItem[];
};

export default async function ToolsHubPage({ searchParams }: { searchParams: SearchParams }) {
  const params = await searchParams;
  const meta = await getShellMeta().catch(() => null);
  const advertiseEnabled = Boolean(meta?.advertise_enabled);
  const param = (value: string | string[] | undefined) => Array.isArray(value) ? value.at(-1) || "" : value || "";
  const isSkills = IS_PRIMARY_SITE && param(params.category) === "skills";
  const query = param(params.q).trim().slice(0, 100);
  const initialScope = normalizeToolScope(isSkills ? "skills" : toolScopeFromFilter(param(params.filter) || undefined));
  const skillsParams: ContentParams = {};
  for (const key of ["q", "tag", "model", "page", "view"] as const) {
    const raw = params[key];
    const value = Array.isArray(raw) ? raw.at(-1) : raw;
    if (typeof value === "string") skillsParams[key] = value;
  }
  const finalSkillsContent = isSkills
    ? <ContentIndex params={skillsParams} skills embedded />
    : undefined;

  const sections: ToolSection[] = [
    {
      id: "utilities",
      heading: "实用工具",
      items: [
        {
          href: TOTP_TOOL_PATH,
          title: "2FA 验证器",
          summary: "在线生成 6 位动态验证码，支持本地缓存与云端加密同步",
          icon: Key,
        },
        {
          href: COST_CALCULATOR_PATH,
          title: "订阅 vs API 计算器",
          summary: "按日常使用强度测算官方订阅与按量 API 成本",
          icon: Calculator,
        },
        {
          href: COMPARE_PATH,
          title: "模型对比",
          summary: "同屏对照主流 AI 订阅档位与公开市场价格",
          icon: Scales,
        },
        {
          href: JSON_TO_COCKPIT_PATH,
          title: "JSON 转 Cockpit",
          summary: "浏览器本地转换 Session / CPA / Sub2 凭证格式",
          icon: Code,
        },
      ],
    },
    {
      id: "market",
      heading: "行情与动态",
      items: [
        ...(IS_PRIMARY_SITE
          ? [
              {
                href: `${ALERTS_PATH}?view=drops`,
                title: "降价榜",
                summary: "近期公开报价降价排行与幅度变化",
                icon: ChartLineDown,
              },
              {
                href: `${ALERTS_PATH}?view=team`,
                title: "Team 车提醒",
                summary: "实时追踪可上车席位与发车倒计时",
                icon: Bell,
              },
            ]
          : []),
        {
          href: REPORTS_PATH,
          title: "价格周报",
          summary: "每周 AI 订阅与中转站价格波动复盘",
          icon: Newspaper,
        },
      ],
    },
    {
      id: "guides",
      heading: "参考与指南",
      items: [
        IS_PRIMARY_SITE
          ? {
              href: GUIDES_PATH,
              title: "购买指南",
              summary: "分清账号、代充、席位与卡密的交付与避坑要点",
              icon: BookOpenText,
            }
          : {
              href: ARTICLES_PATH,
              title: "行情文章",
              summary: "订阅价格、交付方式与工具使用说明",
              icon: BookOpenText,
            },
        {
          href: METHODOLOGY_PATH,
          title: "数据方法",
          summary: "了解采集口径、可比价规则与异常低价判定",
          icon: Info,
        },
        ...(advertiseEnabled
          ? [
              {
                href: ADVERTISE_PATH,
                title: "商务合作",
                summary: "站内赞助与合作展示说明",
                icon: Tag,
              },
            ]
          : []),
      ],
    },
  ];

  if (IS_PRIMARY_SITE) {
    return (
      <main id="main-content" className="shell tools-page">
        <GuideJsonLd data={breadcrumbJsonLd([{ name: "首页", path: "/" }, { name: "AI 工具", path: TOOLS_PATH }])} />
        <AiToolDirectory
          initialScope={initialScope} initialQuery={query} skillsContent={finalSkillsContent}>
          {sections.filter(section => section.id !== "utilities").map(section => (
            <section key={section.id} aria-label={section.heading}>
              <h2 id={'tools-section-' + section.id}>{section.heading}</h2>
              {section.items.map(({ href, title, icon: Icon }) => (
                <Link key={href} href={href} prefetch={false}><Icon size={18} aria-hidden />{title}</Link>
              ))}
            </section>
          ))}
        </AiToolDirectory>
      </main>
    );
  }

  return (
    <InfoPage
      className="tools-page"
      title="工具与行情"
      description="计算订阅成本、比较模型，或查看本周价格变化。"
    >
      <GuideJsonLd
        data={breadcrumbJsonLd([
          { name: "首页", path: "/" },
          { name: "工具与行情", path: TOOLS_PATH },
        ])}
      />
      <div className="space-y-8">
        {sections.map((section) => (
          <section key={section.id} aria-labelledby={`tools-section-${section.id}`}>
            <h2
              id={`tools-section-${section.id}`}
              className="mb-3 text-sm font-semibold tracking-[0.02em] text-[color:var(--muted)]"
            >
              {section.heading}
            </h2>
            <div className="tool-list">
              {section.items.map((item) => {
                const Icon = item.icon;
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    prefetch={false}
                    className="tool-entry group"
                  >
                    <span className="tool-icon">
                      <Icon size={21} aria-hidden="true" />
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="flex items-center justify-between gap-2 text-base font-semibold text-[color:var(--ink)]">
                        <span>{item.title}</span>
                        <CaretRight
                          size={14}
                          aria-hidden="true"
                          className="shrink-0 text-[color:var(--muted)] transition-transform group-hover:translate-x-0.5 group-hover:text-[color:var(--ink)]"
                        />
                      </span>
                      <span className="mt-1 block text-[.8125rem] leading-5 text-[color:var(--muted)]">
                        {item.summary}
                      </span>
                    </span>
                  </Link>
                );
              })}
            </div>
          </section>
        ))}
      </div>
    </InfoPage>
  );
}
