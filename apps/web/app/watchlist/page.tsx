import type { Metadata } from "next";
import { InfoPage } from "@/components/page-shell";
import { WatchlistClient } from "@/components/watchlist-client";

export const metadata: Metadata = {
  title: "关注清单与降价提醒",
  description: "云端持久化监控关注的 AI 订阅商品与目标预期价，实时跟踪价格走势与现货库存，达到降价条件时通过已绑定的邮箱或 QQ 机器人即时推送提醒。",
  alternates: { canonical: "/watchlist" },
  robots: {
    index: true,
    follow: true,
    googleBot: {
      index: false,
      follow: true,
    },
  },
};

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

export default async function WatchlistPage({ searchParams }: { searchParams: SearchParams }) {
  const params = await searchParams;
  const rawState = Array.isArray(params.state) ? params.state.at(-1) : params.state;
  const previewState = rawState === "empty" || rawState === "loading" || rawState === "error" ? rawState : undefined;
  return (
    <InfoPage
      className="watchlist-page"
      title="关注清单"
      description="查看有货价和库存，管理降价提醒。"
    >
      <WatchlistClient previewState={previewState} />
    </InfoPage>
  );
}
