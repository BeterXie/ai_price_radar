import type { Metadata } from "next";
import { InfoPage } from "@/components/page-shell";
import { CostCalculator } from "@/components/cost-calculator";
import { breadcrumbJsonLd, JsonLd } from "@/components/structured-data";
import { getProducts, getRelayStations } from "@/lib/api";
import { buildPlans, initialState, PLAN_SLUGS, QUOTE_PERIOD, relayOptions } from "@/lib/cost-calculator";
import { exactTime } from "@/lib/format";

export const dynamic = "force-dynamic";

const title = "订阅 vs API 月费计算器";
const description = "按月用量对比 ChatGPT、Claude、Gemini 官方订阅、第三方账号报价与 API 中转的每月人民币成本，并计算 API 比订阅更贵的用量平衡点。";

export const metadata: Metadata = {
  title,
  description,
  alternates: { canonical: "/tools/cost-calculator" },
  openGraph: { title: `${title} · AI Price Memory`, description, url: "/tools/cost-calculator", type: "website" },
};

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

export default async function CostCalculatorPage({ searchParams }: { searchParams: SearchParams }) {
  const params = await searchParams;
  const products = PLAN_SLUGS.join(",");
  const [all, month, relayList] = await Promise.all([
    getProducts(new URLSearchParams({ products, limit: "100" }).toString()).catch(() => null),
    getProducts(new URLSearchParams({ products, limit: "100", period: QUOTE_PERIOD }).toString()).catch(() => null),
    getRelayStations().catch(() => null),
  ]);
  const plans = buildPlans(all?.items || [], month?.items || []);
  const relays = relayList?.enabled ? relayOptions(relayList.items) : [];
  const initial = initialState(params, plans, relays);

  return (
    <InfoPage
      eyebrow="指南与工具"
      title={title}
      description="选择用量，比较官方订阅、第三方账号和 API 中转每月要花多少钱。"
      meta={month?.snapshot_at ? <time dateTime={month.snapshot_at}>报价更新：{exactTime(month.snapshot_at)}</time> : plans.length ? null : <span>报价暂时无法读取，API 费用仍可计算</span>}
    >
      <JsonLd data={breadcrumbJsonLd([{ name: "首页", path: "/" }, { name: "AI 模型与订阅对比", path: "/compare" }, { name: title, path: "/tools/cost-calculator" }])} />
      <CostCalculator plans={plans} relays={relays} initial={initial} />
    </InfoPage>
  );
}
