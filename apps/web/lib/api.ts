import { DEFAULT_BANNER_MOTION } from "./home-banner";
import type {
  AdSlotListOut,
  HomeBannerList,
  CatalogOfferGroupPage,
  CatalogResponse,
  CommunitySkillDetail,
  CommunitySkillPage,
  Meta,
  Offer,
  OfferDetail,
  ProductDetail,
  PublicCorrectionPage,
  RelayStationListOut,
  ShopCard,
  ShopDetail,
  ShopListResponse,
  WeeklyReport,
  WeeklyReportSummary,
} from "@/lib/types";


import { cache } from "react";
import { setTimeout as delay } from "node:timers/promises";
import { IS_PRIMARY_SITE, promoApiPath } from "@/lib/brands";
import { getSiteSettings } from "@/lib/site-content";
import { getSnapshotCatalog } from "@/lib/snapshot-catalog";
import { normalizeProductIdentity } from "@/lib/product-identity";
import { canonicalProductSlug } from "@/lib/catalog";
import { parseReportWeek } from "@/lib/weekly-report";

// Keep the final fallback identical to next.config.ts and snapshot-catalog.ts:
// local development assumes the API runs on the host at 127.0.0.1:8000.
const internalBase = process.env.INTERNAL_API_BASE_URL || process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000";

export class ApiError extends Error {
  constructor(public readonly status: number, public readonly path: string) {
    super(`API ${status}: ${path}`);
    this.name = "ApiError";
  }
}

export async function apiFetch<T>(path: string, retries = 1, init?: RequestInit, timeoutMs = 6000): Promise<T> {
  const deadline = AbortSignal.timeout(timeoutMs);
  const budget = init?.signal ? AbortSignal.any([deadline, init.signal]) : deadline;
  const options: RequestInit = {
    ...(init?.next ? {} : { cache: "no-store" }),
    ...init,
  };
  const safeToRetry = ["GET", "HEAD"].includes((options.method || "GET").toUpperCase());
  const maxRetries = safeToRetry ? Math.min(Math.max(retries, 0), 1) : 0;
  const expiresAt = Date.now() + timeoutMs;
  for (let attempt = 0; ; attempt += 1) {
    budget.throwIfAborted();
    let delayMs = 100;
    try {
      const response = await fetch(internalBase + path, {
        ...options,
        // A cold query can exceed three seconds while remaining within budget.
        // Aborting it early and retrying repeats database work already in flight.
        signal: budget,
      });
      if (response.ok) return (await response.json()) as T;
      const retryAfter = Number(response.headers?.get("retry-after"));
      if (Number.isFinite(retryAfter) && retryAfter > 0) delayMs = retryAfter * 1000;
      await response.body?.cancel();
      const retryable429 = response.status === 429 && path.split("?", 1)[0] !== "/api/v1/catalog/groups";
      if (!(retryable429 || response.status >= 500) ||
          attempt >= maxRetries || delayMs >= expiresAt - Date.now()) {
        throw new ApiError(response.status, path);
      }
    } catch (error) {
      // Fetch may surface a generic AbortError while reading a response body.
      // Preserve the actual deadline or caller cancellation reason.
      budget.throwIfAborted();
      if (error instanceof ApiError || attempt >= maxRetries ||
          (error instanceof Error && (error.name === "AbortError" || error.name === "TimeoutError"))) throw error;
    }
    await delay(delayMs, undefined, { signal: budget }).catch((error) => {
      budget.throwIfAborted();
      throw error;
    });
  }
}

export async function getProducts(query = ""): Promise<CatalogResponse> {
  const params = new URLSearchParams(query);
  if (params.has("products")) {
    const slugs = params.getAll("products").flatMap((value) => value.split(",").map((slug) => canonicalProductSlug(slug.trim())));
    params.set("products", [...new Set(slugs)].join(","));
    query = params.toString();
  }
  const clean = query.trim();
  if (!clean || clean === "sort=quality") {
    // Old immutable snapshots still contain separate Pro 5x/20x categories.
    // Use the live catalog until a canonical snapshot is published.
    const snapshotData = await getSnapshotCatalog().catch(() => null);
    if (snapshotData && snapshotData.items.length > 0 && snapshotData.items.every((item) => canonicalProductSlug(item.slug) === item.slug)) {
      return { ...snapshotData, items: snapshotData.items.map(normalizeProductIdentity) };
    }
    if (clean === "sort=quality") query = "sort=quality&limit=100";
  }
  const data = await apiFetch<CatalogResponse>(`/api/v1/products${query ? `?${query}` : ""}`, 1, { next: { revalidate: 30 } });
  if (clean === "sort=quality" && data.items.length < data.total && data.items.length > 0) {
    const items = [...data.items];
    while (items.length < data.total) {
      const page = new URLSearchParams({ sort: "quality", limit: "100", offset: String(items.length) });
      if (data.snapshot_id) page.set("snapshot", String(data.snapshot_id));
      const more = await getProducts(page.toString());
      if (!more.items.length || more.snapshot_id !== data.snapshot_id || more.total !== data.total) {
        throw new Error("商品目录已更新，请刷新后重试。");
      }
      items.push(...more.items);
      data.offer_count += more.offer_count;
      data.in_stock_count += more.in_stock_count;
      data.comparable_offer_count += more.comparable_offer_count;
      data.trusted_offer_count += more.trusted_offer_count;
    }
    return { ...data, items: items.map(normalizeProductIdentity) };
  }
  return { ...data, items: data.items.map(normalizeProductIdentity) };
}

export async function getCatalogGroups(query = ""): Promise<CatalogOfferGroupPage> {
  return apiFetch(`/api/v1/catalog/groups${query ? `?${query}` : ""}`, 1, { next: { revalidate: 30 } });
}

export const getProduct = cache(async function getProduct(slug: string, query = ""): Promise<ProductDetail | null> {
  try {
    const product = await apiFetch<ProductDetail>(`/api/v1/products/${encodeURIComponent(canonicalProductSlug(slug))}${query ? `?${query}` : ""}`, 1, {
      next: { revalidate: 30 },
    });
    return normalizeProductIdentity(product);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
});

export function isCatalogBusy(error: unknown): boolean {
  return (error instanceof ApiError && [502, 503, 504].includes(error.status))
    || (error instanceof Error && error.name === "TimeoutError");
}

// Metadata and page content read the same product. Only a real 404
// means the product does not exist. A busy reader has no stock verdict.
export async function getProductForPage(slug: string, query: string): Promise<ProductDetail | null | "busy"> {
  try {
    return await getProduct(slug, query);
  } catch (error) {
    if (isCatalogBusy(error)) return "busy";
    throw error;
  }
}

export const getOffer = cache(async function getOffer(id: string): Promise<OfferDetail | null> {
  if (!/^[1-9]\d*$/.test(id) || !Number.isSafeInteger(Number(id))) return null;
  try {
    return await apiFetch<OfferDetail>(`/api/v1/offers/${id}`, 1, { cache: "no-store" });
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
});

export async function getShop(token: string, query = ""): Promise<ShopDetail | null> {
  // Page params can retain URL escapes while metadata receives the decoded token.
  try {
    token = decodeURIComponent(token);
  } catch {
    return null;
  }
  return fetchShopPage(token, query);
}

// Metadata and body share one request. Only the API cache knows when the
// snapshot changes, so the first visitor must not receive stale shop stock.
const fetchShopPage = cache(async (token: string, query: string): Promise<ShopDetail | null> => {
  try {
    return await apiFetch(`/api/v1/shops/${encodeURIComponent(token)}${query ? `?${query}` : ""}`, 1, { cache: "no-store" });
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
});

/** Returns a flat list of shop tokens for callers that only need identifiers. */
export async function getShopTokens(): Promise<string[]> {
  return apiFetch<string[]>("/api/v1/shops", 1, { next: { revalidate: 120 } });
}

/** Returns paginated ShopCard list for directory / source pages. */
export async function getShopCards(query = ""): Promise<ShopListResponse> {
  return apiFetch<ShopListResponse>(`/api/v1/shops/cards${query ? `?${query}` : ""}`, 1, { next: { revalidate: 60 } });
}

export const getMeta = cache(async function getMeta(): Promise<Meta> {
  // Metadata is required by pages and the sitemap. Use the shared bounded
  // read budget so cold database/cache reads can finish during a release.
  const meta = await apiFetch<Meta>("/api/v1/meta", 1, {
    next: { revalidate: 300 },
  });
  if (IS_PRIMARY_SITE) return meta;
  const settings = await getSiteSettings();
  return { ...meta, advertise_enabled: settings.advertise_enabled, relay_hub_enabled: settings.relay_hub_enabled,
    site_notice: { enabled: Boolean(settings.notice_title), badge: "公告", title: settings.notice_title, content: settings.notice_content, link_text: settings.notice_link ? "查看详情" : "", link_url: settings.notice_link },
    community_notice: { title: "", desc: "", qq_group: "", btn_text: "", ...meta.community_notice, enabled: false },
  };
});

/** Fresh editorial banners with a bounded read budget; failure collapses the placement. */
export async function getHomeBanners(): Promise<HomeBannerList> {
  try {
    return await apiFetch<HomeBannerList>("/api/v1/home-banners", 0, { cache: "no-store" }, 1200);
  } catch {
    return { enabled: false, autoplay: false, motion: DEFAULT_BANNER_MOTION, items: [] };
  }
}

/** Live ad slots for a placement. Never throws: a failed ad read must not break a page. */
export async function getAdSlots(placement: string, limit = 3, sponsorDomain?: string): Promise<AdSlotListOut> {
  try {
    const query = new URLSearchParams({ placement, limit: String(limit) });
    if (sponsorDomain) query.set("sponsor_domain", sponsorDomain);
    return await apiFetch<AdSlotListOut>(
      promoApiPath(`/ads?${query}`),
      0,
      {
          ...(placement === "shop_submit" || placement === "relay_hub" || placement.endsWith("_feed") || placement.endsWith("_detail")
            ? { cache: "no-store" as const }
            : { next: { revalidate: 60 } }),
        signal: AbortSignal.timeout(1500),
      },
    );
  } catch {
    return { items: [], enabled: false };
  }
}

export async function getRelayStations(): Promise<RelayStationListOut> {
  return apiFetch<RelayStationListOut>(promoApiPath(IS_PRIMARY_SITE ? "/relays?summary=true" : "/relays"), 1, { cache: "no-store" }, 10000);
}

export async function getCorrections(query = ""): Promise<PublicCorrectionPage> {
  return apiFetch(`/api/v1/corrections${query ? `?${query}` : ""}`);
}

// Completed weeks are immutable on the API side; a short page cache still lets
// a newly completed week appear within minutes.
export const getWeeklyReports = cache(async function getWeeklyReports(): Promise<WeeklyReportSummary[]> {
  const data = await apiFetch<{ items: WeeklyReportSummary[] }>("/api/v1/reports/weekly", 1, { next: { revalidate: 600 } });
  return data.items;
});

export const getWeeklyReport = cache(async function getWeeklyReport(week: string): Promise<WeeklyReport | null> {
  if (!parseReportWeek(week)) return null;
  try {
    return await apiFetch<WeeklyReport>(`/api/v1/reports/weekly/${week}`, 1, { next: { revalidate: 600 } });
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
});

export async function getSkills(query = ""): Promise<CommunitySkillPage | null> {
  try {
    return await apiFetch<CommunitySkillPage>(`/api/v1/skills${query ? `?${query}` : ""}`);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}

export const getSkillDetail = cache(async function getSkillDetail(slug: string): Promise<CommunitySkillDetail | null> {
  try {
    return await apiFetch<CommunitySkillDetail>(`/api/v1/skills/${encodeURIComponent(slug)}`, 1, {
      next: { revalidate: 60, tags: [`skill:${slug}`] },
    });
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
});
