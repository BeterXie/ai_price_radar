"use client";

import { useEffect, useState } from "react";
import { RelayModelCatalog } from "@/components/relay-model-catalog";
import type { RelayGroup, RelayModelCatalog as Catalog } from "@/lib/types";

type State = { status: "loading" } | { status: "error" } | { status: "ready"; catalog: Catalog };

/** Mounted only when a directory card is opened. The list never sends model bodies. */
export function RelayModelDetails({ stationId, group, now, automaticGroup = false }: { stationId: number; group?: RelayGroup | null; now: number; automaticGroup?: boolean }) {
  const [state, setState] = useState<State>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 10000);
    let disposed = false;
    setState({ status: "loading" });
    fetch(`${process.env.NEXT_PUBLIC_API_BASE_URL || ""}/api/v1/relays/${stationId}/models`, {
      signal: controller.signal, cache: "no-store",
    }).then(async (response) => {
      if (!response.ok) throw new Error(`API ${response.status}`);
      return await response.json() as Catalog;
    }).then((catalog) => { if (!disposed) setState({ status: "ready", catalog }); })
      .catch(() => { if (!disposed) setState({ status: "error" }); })
      .finally(() => window.clearTimeout(timeout));
    return () => { disposed = true; window.clearTimeout(timeout); controller.abort(); };
  }, [stationId, attempt]);

  if (state.status === "loading") return <p className="mt-3 text-xs text-[color:var(--muted)]" role="status">正在加载模型…</p>;
  if (state.status === "error") return <p className="mt-3 text-xs" role="status">模型加载失败 <button type="button" className="underline underline-offset-4" onClick={() => setAttempt(value => value + 1)}>重试</button></p>;
  const completeGroup = automaticGroup ? state.catalog.group_catalog.groups.find(item => item.id === group?.id) : group;
  return <RelayModelCatalog key={group?.id || "all"} catalog={state.catalog} group={completeGroup ?? group} now={now} />;
}
