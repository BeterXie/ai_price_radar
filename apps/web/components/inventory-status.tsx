"use client";

import { useEffect, useState } from "react";
import { ArrowClockwise } from "@phosphor-icons/react";
import { apiTimestamp } from "@/lib/format";

type InventoryStats = {
  state: string | null;
  pending_shops: number;
  last_received_at: string | null;
  last_published_at: string | null;
  lag_seconds: number | null;
  applied: number;
  wait_seconds: number;
  retries: number;
};

const states: Record<string, string> = {
  queued: "排队中", running: "采集中", receiving: "回传中", collected: "等待发布",
  publishing: "发布中", published: "已发布", retry: "等待重试", failed: "失败",
};

export function inventoryTime(value?: string | null) {
  const time = value ? apiTimestamp(value) : NaN;
  return Number.isFinite(time) ? new Date(time).toLocaleString("zh-CN", {
    timeZone: "Asia/Shanghai", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false,
  }) : "暂无";
}

export function InventoryStatus({ api, adminKey }: { api: string; adminKey: string }) {
  const [data, setData] = useState<InventoryStats | null>(null);
  const [reload, setReload] = useState(0);
  const [failed, setFailed] = useState(false);
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    let pending = false;
    const load = async () => {
      if (document.hidden || pending) return;
      pending = true;
      setLoading(true);
      try {
        const response = await fetch(`${api}/api/v1/admin/inventory-status`, {
          headers: { "X-Admin-Key": adminKey }, signal: controller.signal, cache: "no-store",
        });
        if (!response.ok) throw new Error();
        const result = await response.json();
        if (!controller.signal.aborted) { setData(result); setFailed(false); }
      } catch {
        if (!controller.signal.aborted) setFailed(true);
      } finally {
        pending = false;
        if (!controller.signal.aborted) setLoading(false);
      }
    };
    void load();
    const timer = window.setInterval(load, 60000);
    document.addEventListener("visibilitychange", load);
    return () => { controller.abort(); window.clearInterval(timer); document.removeEventListener("visibilitychange", load); };
  }, [api, adminKey, reload]);
  const warning = data && (data.state === "failed" || data.wait_seconds > 300 || (data.lag_seconds ?? 0) > 300);
  return <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-[color:var(--muted)]">
    <strong className="text-[color:var(--ink)]">链动库存</strong>
    {failed ? <span role="alert">状态读取失败</span> : data ? <>
      <span className={warning ? "status-pill status-warning" : ""}>{states[data.state ?? ""] || "暂无任务"}</span>
      <span>最近回传 {inventoryTime(data.last_received_at)}</span>
      {data.lag_seconds !== null && <span>入库延迟 {data.lag_seconds} 秒</span>}
      <span>本轮更新 {data.applied} 条</span>
      <span>待核验 {data.pending_shops} 家</span>
      {data.wait_seconds > 0 && <span>等待发布 {Math.ceil(data.wait_seconds / 60)} 分钟</span>}
      {data.retries > 0 && <span>已重试 {data.retries} 次</span>}
      <span>全量发布 {inventoryTime(data.last_published_at)}</span>
    </> : <span>读取中</span>}
    <button type="button" title="刷新库存状态" aria-label="刷新库存状态" className="p-2" disabled={loading} onClick={() => setReload(v => v + 1)}>
      <ArrowClockwise size={16} className={loading ? "motion-safe:animate-spin" : ""} />
    </button>
  </div>;
}
