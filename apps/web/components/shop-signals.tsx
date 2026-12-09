import Link from "next/link";
import { SHOP_SIGNALS_METHOD_HREF, shopSignalItems, shopSignalSummary } from "@/lib/shop-signals";
import type { ShopTrustSignals } from "@/lib/types";

export function ShopSignalsPanel({ signals }: { signals: ShopTrustSignals }) {
  return (
    <section id="shop-signals" className="mt-4 scroll-mt-24" aria-labelledby="shop-signals-title">
      <div className="flex items-baseline justify-between gap-3">
        <h2 id="shop-signals-title" className="text-sm font-semibold">店铺信号</h2>
        <Link prefetch={false} href={SHOP_SIGNALS_METHOD_HREF} className="text-xs font-medium text-[color:var(--muted)] underline underline-offset-4 hover:text-[color:var(--ink)]">计算方式</Link>
      </div>
      <dl className="data-strip shop-signal-grid mt-3 grid-cols-2 lg:grid-cols-4">
        {shopSignalItems(signals).map((item) => (
          <div key={item.key} className="data-cell">
            <dt className="data-label">{item.label}</dt>
            <dd className="data-value">{item.value}</dd>
            <dd className="mt-1 text-xs leading-5 text-[color:var(--muted)]">{item.detail}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

export function ShopSignalsSummary({ signals, shopToken }: { signals: ShopTrustSignals | null | undefined; shopToken: string }) {
  const parts = shopSignalSummary(signals);
  if (!parts.length) return null;
  return (
    <p className="mt-5 flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-[color:var(--muted)]">
      <span className="font-semibold text-[color:var(--ink)]">店铺信号</span>
      {parts.map((part) => <span key={part} className="before:mr-2 before:content-['·']">{part}</span>)}
      <Link prefetch={false} href={`/shops/${encodeURIComponent(shopToken)}#shop-signals`} className="font-medium text-[color:var(--ink)] underline underline-offset-4">查看详情</Link>
    </p>
  );
}
