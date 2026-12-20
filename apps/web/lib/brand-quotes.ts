import { ALL_PRODUCTS, DELIVERY_TYPE_LABELS, PERIOD_LABELS } from "./catalog";
import type { Offer } from "./types";

export function quoteBrand(slug: string): string {
  return ALL_PRODUCTS.find((product) => product.slug === slug)?.brand || "其他商品";
}

export function quoteDelivery(offer: Offer): string {
  return offer.delivery_type === "session_token" ? "账号凭据" : DELIVERY_TYPE_LABELS[offer.delivery_type] || "其他商品";
}

export function quotePeriod(offer: Offer): { label: string; known: boolean } {
  const known = Boolean(offer.service_period && offer.service_period !== "unknown" && PERIOD_LABELS[offer.service_period]);
  return {
    label: known ? PERIOD_LABELS[offer.service_period] : "期限未注明",
    known,
  };
}

export function quoteCategory(offer: Offer): string {
  return `${quoteDelivery(offer)} · ${quotePeriod(offer).label}`;
}

/** Freshness-aware stock state; payloads without stock_state fall back to the raw status. */
export function quoteStockState(offer: Offer): string {
  return offer.stock_state || offer.stock_status;
}

/** Only a recently confirmed in-stock report counts as available. */
export function quoteAvailable(offer: Offer): boolean {
  return quoteStockState(offer) === "in_stock";
}

/** Keep zero stock distinct from missing inventory and never use a group's stock as a seller's. */
export function quoteInventory(offer: Offer): string {
  const state = quoteStockState(offer);
  if (state === "unavailable") return "已下架/不可用";
  if (state === "out_of_stock") return "缺货";
  if (state === "unconfirmed") return "待确认";
  if (state === "in_stock") return offer.stock_count === null ? "有货 · 数量未提供" : `有货 · ${offer.stock_count}`;
  return offer.stock_count === null ? "库存未知" : `库存 ${offer.stock_count} · 状态待确认`;
}

export type SearchClickContext = { q: string; position: number };

/** Attribution for clicks on a search result list: the query and the 1-based row. */
export function searchClickContext(filterQuery: string, position: number): SearchClickContext | undefined {
  const q = (new URLSearchParams(filterQuery).get("q") || "").trim();
  if (!q || q.length > 100 || !Number.isInteger(position) || position < 1 || position > 500) return undefined;
  return { q, position };
}

/** Click beacon options; the JSON body is sent as text/plain so keepalive needs no CORS preflight. */
export function offerClickInit(context?: SearchClickContext): RequestInit {
  const init: RequestInit = { method: "POST", credentials: "include", keepalive: true };
  return context ? { ...init, body: JSON.stringify(context) } : init;
}

export function quoteProductHref(slug: string, filterQuery: string): string {
  const query = new URLSearchParams(filterQuery);
  for (const key of ["brand", "platform", "product", "offset", "limit", "snapshot"]) query.delete(key);
  if (query.get("comparable") === "true") query.delete("comparable");
  else if (!query.has("comparable")) query.set("comparable", "false");
  return `/products/${encodeURIComponent(slug)}${query.size ? `?${query}` : ""}`;
}
