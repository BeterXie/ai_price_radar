const DEFAULT_BASE_URL = "https://ai.pricememo.cn";
const DEFAULT_TIMEOUT_MS = 15_000;
const SLUG_RE = /^[a-z0-9][a-z0-9-]{0,80}$/;

export function normalizeBaseUrl(rawUrl = DEFAULT_BASE_URL) {
  const value = String(rawUrl || DEFAULT_BASE_URL).trim();
  let parsed;
  try {
    parsed = new URL(value);
  } catch {
    throw new Error(`Invalid base URL: ${value}`);
  }
  if (parsed.protocol !== "https:" && parsed.protocol !== "http:") {
    throw new Error(`Unsupported base URL protocol: ${parsed.protocol}`);
  }
  return parsed.origin + parsed.pathname.replace(/\/+$/, "");
}

export function validateSlug(slug) {
  const normalized = String(slug ?? "").trim().toLowerCase();
  if (!SLUG_RE.test(normalized)) {
    throw new Error(
      `Invalid product slug "${slug}". Expected lowercase letters, digits, and hyphens (e.g. "chatgpt-plus", "claude-pro").`
    );
  }
  return normalized;
}

export function clampInt(value, { fallback, min, max }) {
  if (value === undefined || value === null || value === "") return fallback;
  const num = Number(value);
  if (!Number.isFinite(num)) return fallback;
  return Math.min(max, Math.max(min, Math.trunc(num)));
}

export function createApiClient({
  baseUrl = process.env.AI_PRICE_MEMORY_BASE_URL || DEFAULT_BASE_URL,
  timeoutMs = Number(process.env.AI_PRICE_MEMORY_TIMEOUT_MS || DEFAULT_TIMEOUT_MS),
  fetchImpl = globalThis.fetch,
} = {}) {
  const origin = normalizeBaseUrl(baseUrl);
  const safeTimeout = clampInt(timeoutMs, { fallback: DEFAULT_TIMEOUT_MS, min: 1000, max: 60_000 });

  async function fetchJson(path, query = {}) {
    const url = new URL(`${origin}${path}`);
    for (const [key, value] of Object.entries(query)) {
      if (value === undefined || value === null || value === "") continue;
      url.searchParams.set(key, String(value));
    }

    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), safeTimeout);
    try {
      const response = await fetchImpl(url.toString(), {
        method: "GET",
        headers: {
          Accept: "application/json",
          "User-Agent": "ai-price-memory-mcp/0.1.0",
        },
        signal: controller.signal,
      });
      if (!response.ok) {
        const bodyText = await response.text().catch(() => "");
        throw new Error(`Upstream HTTP ${response.status} for ${path}: ${bodyText.slice(0, 200)}`);
      }
      return await response.json();
    } catch (error) {
      if (error?.name === "AbortError") {
        throw new Error(`Request timed out after ${safeTimeout}ms for ${path}`);
      }
      throw error;
    } finally {
      clearTimeout(timer);
    }
  }

  return {
    baseUrl: origin,

    async listProducts({ brand, q, inStock, sort, limit, offset } = {}) {
      const safeLimit = clampInt(limit, { fallback: 20, min: 1, max: 100 });
      const safeOffset = clampInt(offset, { fallback: 0, min: 0, max: 500 });
      const data = await fetchJson("/api/v1/products", {
        brand: brand?.trim() || undefined,
        q: q?.trim() || undefined,
        in_stock: inStock === true ? "true" : undefined,
        sort: sort?.trim() || undefined,
        limit: safeLimit,
        offset: safeOffset,
      });

      const items = Array.isArray(data?.items) ? data.items : [];
      return {
        source: `${origin}/products`,
        snapshot_id: data?.snapshot_id ?? null,
        snapshot_at: data?.snapshot_at ?? null,
        total: data?.total ?? items.length,
        offer_count: data?.offer_count ?? null,
        in_stock_count: data?.in_stock_count ?? null,
        items: items.map((p) => ({
          slug: p.slug,
          display_name: p.display_name,
          brand: p.brand,
          product_type: p.product_type,
          price_currency: p.price_currency,
          lowest_price: p.lowest_price,
          related_lowest_price: p.related_lowest_price,
          median_price: p.median_price,
          offer_count: p.offer_count,
          in_stock_count: p.in_stock_count,
          source_count: p.source_count,
          official_reference: p.official_reference
            ? {
                plan: p.official_reference.plan,
                price: p.official_reference.price,
                currency: p.official_reference.currency,
                billing_period: p.official_reference.billing_period,
              }
            : null,
          last_updated_at: p.last_updated_at,
          url: `${origin}/products/${p.slug}`,
        })),
      };
    },

    async getProductQuotes({ slug, inStock = true, deliveryType, period, autoDelivery, search, limit, offset } = {}) {
      const safeSlug = validateSlug(slug);
      const safeLimit = clampInt(limit, { fallback: 15, min: 1, max: 50 });
      const safeOffset = clampInt(offset, { fallback: 0, min: 0, max: 500 });

      const data = await fetchJson(`/api/v1/products/${safeSlug}/groups`, {
        in_stock: inStock ? "true" : undefined,
        delivery_type: deliveryType?.trim() || undefined,
        period: period?.trim() || undefined,
        auto_delivery: typeof autoDelivery === "boolean" ? String(autoDelivery) : undefined,
        search: search?.trim() || undefined,
        limit: safeLimit,
        offset: safeOffset,
      });

      const items = Array.isArray(data?.items) ? data.items : [];
      return {
        product_slug: safeSlug,
        product_url: `${origin}/products/${safeSlug}`,
        total_groups: data?.total ?? items.length,
        items: items.map((group) => {
          const rep = group.representative || {};
          return {
            title: rep.original_name || group.product_name || "",
            price: rep.price ?? null,
            currency: rep.currency || "CNY",
            stock_status: rep.stock_status ?? null,
            stock_count: rep.stock_count ?? null,
            delivery_type: rep.delivery_type ?? null,
            service_period: rep.service_period ?? null,
            warranty: rep.warranty ?? null,
            auto_delivery: rep.auto_delivery ?? null,
            is_comparable: rep.is_comparable ?? null,
            is_trusted_price: rep.is_trusted_price ?? null,
            low_price_warning: rep.low_price_warning ?? null,
            shop_name: rep.shop_name ?? null,
            source_platform: rep.source_platform_label || rep.source_platform || null,
            same_item_shop_count: group.shop_count ?? group.offer_count ?? null,
            source_url: rep.source_url ?? null,
            last_seen_at: rep.last_seen_at ?? null,
          };
        }),
      };
    },

    async getProductPriceHistory({ slug, days } = {}) {
      const safeSlug = validateSlug(slug);
      const safeDays = clampInt(days, { fallback: 30, min: 1, max: 90 });
      const data = await fetchJson(`/api/v1/products/${safeSlug}/history`, {
        days: safeDays,
      });
      const allPoints = Array.isArray(data?.trend) ? data.trend : [];
      const points = allPoints.slice(-safeDays);
      return {
        product_slug: safeSlug,
        days: safeDays,
        product_url: `${origin}/products/${safeSlug}`,
        point_count: points.length,
        trend: points.map((pt) => ({
          date: pt.bucket_at,
          currency: pt.price_currency || "CNY",
          trusted_lowest_price: pt.trusted_lowest_price,
          median_price: pt.median_price,
          in_stock_count: pt.in_stock_count,
          observation_count: pt.observation_count,
        })),
      };
    },

    async listRelayStations({ onlyHealthy = false, sortBy = "availability", limit } = {}) {
      const safeLimit = clampInt(limit, { fallback: 20, min: 1, max: 100 });
      const data = await fetchJson("/api/v1/relays");
      let items = Array.isArray(data?.items) ? data.items : [];

      if (onlyHealthy) {
        items = items.filter((r) => r?.health?.status === "healthy");
      }

      const num = (v, fallback) => (typeof v === "number" && Number.isFinite(v) ? v : fallback);
      if (sortBy === "cache") {
        items = [...items].sort(
          (a, b) => num(b?.health?.cache_hit_rate_24h, -1) - num(a?.health?.cache_hit_rate_24h, -1)
        );
      } else if (sortBy === "latency") {
        items = [...items].sort(
          (a, b) => num(a?.health?.first_token_p50_ms, 1e9) - num(b?.health?.first_token_p50_ms, 1e9)
        );
      } else {
        items = [...items].sort(
          (a, b) => num(b?.health?.availability_7d, -1) - num(a?.health?.availability_7d, -1)
        );
      }

      const sliced = items.slice(0, safeLimit);
      return {
        source: `${origin}/relays`,
        total: items.length,
        returned: sliced.length,
        items: sliced.map((r) => {
          const h = r.health || {};
          return {
            id: r.id,
            name: r.name,
            tagline: r.tagline || "",
            price_note: r.price_note || "",
            billing_note: r.billing_note || "",
            is_sponsored: Boolean(r.is_sponsored),
            health_status: h.status ?? "unknown",
            probe_model: h.probe_model ?? null,
            probe_protocol: h.probe_protocol ?? null,
            availability_7d_pct: h.availability_7d ?? null,
            success_rate_24h_pct: h.success_rate_24h ?? null,
            cache_hit_rate_24h_pct: h.cache_hit_rate_24h ?? null,
            first_token_p50_ms: h.first_token_p50_ms ?? null,
            latency_ms: h.latency_ms ?? null,
            connect_latency_ms: h.connect_latency_ms ?? null,
            checked_at: h.checked_at ?? null,
            url: r.url ?? null,
          };
        }),
      };
    },

    async getLatestSnapshot() {
      const latest = await fetchJson("/data/latest.json");
      return {
        discovery_url: `${origin}/.well-known/price-radar.json`,
        docs_url: `${origin}/price-radar-api.md`,
        ...latest,
      };
    },
  };
}
