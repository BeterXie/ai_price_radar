"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ListBullets, SquaresFour } from "@phosphor-icons/react/ssr";
import { SlidingGroup } from "@/components/motion/sliding-segments";
import { RelayStationCard } from "@/components/relay-station-card";
import { RelayRefresh } from "@/components/relay-refresh";
import { IS_PRIMARY_SITE } from "@/lib/brands";
import type { AdSlotPublic, RelayStationPublic } from "@/lib/types";

function stationLogo(station: RelayStationPublic, campaign?: AdSlotPublic) {
  if (!station.is_sponsored || !campaign?.image_url || station.name !== campaign.sponsor_name) return;
  if (!URL.canParse(station.url) || !URL.canParse(campaign.link_url)) return;
  if (new URL(station.url).origin === new URL(campaign.link_url).origin) return campaign.image_url;
}

export function RelayDirectory({ stations, initialView, initialNow, sponsor, revision, stale = false }: {
  stations: RelayStationPublic[];
  initialView: "list" | "card";
  initialNow: number;
  sponsor?: AdSlotPublic;
  revision?: string;
  stale?: boolean;
}) {
  const [view, setView] = useState(initialView);
  useEffect(() => {
    const readView = () => {
      const selected = new URLSearchParams(window.location.search).get("view");
      setView(selected === "card" || selected === "list" ? selected : initialView);
    };
    readView();
    window.addEventListener("popstate", readView);
    return () => window.removeEventListener("popstate", readView);
  }, [initialView]);
  const Heading = IS_PRIMARY_SITE ? "h1" : "h2";
  return <>
    <div className="relay-directory-toolbar">
      <Heading>{IS_PRIMARY_SITE ? "AI 服务" : "已收录中转站"} <span>{stations.length}</span></Heading>
      <div className="relay-directory-actions">
        <RelayRefresh revision={revision} stale={stale} />
        <Link href="/shops/submit?type=relay" className="button-secondary relay-apply">申请录入中转站</Link>
        <SlidingGroup role="group" ariaLabel="中转站展示方式" activeKey={view} className="relay-view-switch inline-flex items-center gap-1 rounded-xl border border-[color:var(--line)] bg-[color:var(--panel)] p-1 text-xs">
          {(["list", "card"] as const).map(mode => {
            const Icon = mode === "card" ? SquaresFour : ListBullets;
            return <button key={mode} type="button" aria-label={mode === "card" ? "卡片展示" : "列表展示"}
              aria-pressed={view === mode} onClick={() => {
                if (mode === view) return;
                setView(mode);
                const url = new URL(window.location.href);
                url.searchParams.set("view", mode);
                window.history.pushState(null, "", url.pathname + url.search + url.hash);
              }}
              className={`inline-flex min-h-11 items-center gap-1.5 rounded-lg px-3 font-semibold transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:var(--brand)] ${view === mode ? "bg-[color:var(--ink)] text-[color:var(--panel)]" : "text-[color:var(--muted)] hover:text-[color:var(--foreground)]"}`}>
              <Icon size={16} aria-hidden />{mode === "card" ? "卡片" : "列表"}
            </button>;
          })}
        </SlidingGroup>
      </div>
    </div>
    {stale && <p className="mt-2 text-sm text-[color:var(--warning)]" role="status">检测数据更新延迟，以下为最近一次保存的结果。</p>}
    <p className="mt-2 text-xs leading-6 text-[color:var(--muted)]">每小时对各中转站当前配置的模型进行可用性、重复输入缓存率与「鹈鹕测智」SVG 2D 动画实测采样；点击缩略图可在隔离沙箱中全屏查看画作细节。</p>
    <div className="relay-grid mt-4" data-view={view}>
      {stations.map(station => <RelayStationCard key={station.id} station={station} view={view} initialNow={initialNow} sponsorLogo={stationLogo(station, sponsor)} />)}
    </div>
  </>;
}
