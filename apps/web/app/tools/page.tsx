import type { Metadata } from "next";
import Link from "next/link";
import {
  ArrowRight,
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
  TOOLS_PATH,
  TOTP_TOOL_PATH,
} from "@/lib/mobile-tabbar";
import { REPORTS_PATH } from "@/lib/weekly-report";
import { getShellMeta } from "@/lib/site-shell";

export const metadata: Metadata = {
  title: "实用工具与指南",
  description: "一站式聚合在线 2FA 验证器、订阅 vs API 月费计算器、AI 模型对比、降价榜、Team 车提醒、每周价格周报与购买避坑指南。",
  alternates: { canonical: TOOLS_PATH },
};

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

export default async function ToolsHubPage() {
  const meta = await getShellMeta().catch(() => null);
  const advertiseEnabled = Boolean(meta?.advertise_enabled);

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

  return (
    <InfoPage
      eyebrow="工具中心"
      title="工具与行情"
      description="常用验证与测算工具、实时行情榜单和购买参考。"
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
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {section.items.map((item) => {
                const Icon = item.icon;
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    prefetch={false}
                    className="group flex items-start gap-3 rounded-xl border border-[color:var(--line)] bg-[color:var(--panel)] p-4 transition-colors hover:border-[color:var(--ink)] hover:bg-[color:var(--subtle)]"
                  >
                    <span className="mt-0.5 grid h-9 w-9 shrink-0 place-items-center rounded-lg border border-[color:var(--line)] bg-[color:var(--subtle)] text-[color:var(--ink)]">
                      <Icon size={18} aria-hidden="true" />
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="flex items-center justify-between gap-2 text-sm font-semibold text-[color:var(--ink)]">
                        <span className="truncate">{item.title}</span>
                        <ArrowRight
                          size={14}
                          aria-hidden="true"
                          className="shrink-0 text-[color:var(--muted)] transition-transform group-hover:translate-x-0.5 group-hover:text-[color:var(--ink)]"
                        />
                      </span>
                      <span className="mt-1 block text-xs leading-5 text-[color:var(--muted)]">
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
