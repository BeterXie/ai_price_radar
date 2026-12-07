import type { AdSlotPublic } from "@/lib/types";
import { SponsorCard } from "./sponsor-card";

export function SponsorGroup({ items, className = "", variant = "compact" }: {
  items: AdSlotPublic[]; className?: string; variant?: "compact" | "inline";
}) {
  if (!items.length) return null;
  return <aside className={`sponsor-group ${className}`} aria-label="赞助伙伴" data-count={items.length}>
    {items.map((item) => <div key={item.id} data-placement={item.placement}><SponsorCard item={item} variant={variant} /></div>)}
  </aside>;
}
