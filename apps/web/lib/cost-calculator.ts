import type { ProductCard, RelayStationPublic } from "./types";
import { relayGroups } from "./relay-groups";
import { API_MODEL_PRICES, apiModelById, type ApiModelPrice, type ApiProvider } from "./api-model-prices";

/** Standard products offered in the calculator, in display order. */
export const PLAN_SLUGS = [
  "chatgpt-plus", "chatgpt-pro-100", "chatgpt-pro-200",
  "claude-pro", "claude-max-5x", "claude-pro-20x",
  "gemini-plus", "gemini-pro", "gemini-ultra-5x", "gemini-ultra-20x",
] as const;

/** Account quotes are monthly costs only when the offer period is one month. */
export const QUOTE_PERIOD = "one_month";

export const COST_CALCULATOR_PATH = "/tools/cost-calculator";
export const DEFAULT_USD_CNY = 6.7;
export const DEFAULT_RECHARGE_CNY = 1;
export const DEFAULT_GROUP_RATIO = 1;

export type UsagePreset = { id: string; label: string; inputM: number; outputM: number; cacheHitRate: number };

// Presets are editable starting points, not measurements.
export const USAGE_PRESETS: readonly UsagePreset[] = [
  { id: "chat", label: "轻度聊天", inputM: 2, outputM: 0.5, cacheHitRate: 0.2 },
  { id: "agent", label: "重度编程 Agent", inputM: 400, outputM: 4, cacheHitRate: 0.9 },
  { id: "batch", label: "批量自动化", inputM: 50, outputM: 10, cacheHitRate: 0.3 },
];

export type CalculatorPlan = {
  slug: string;
  name: string;
  provider: ApiProvider | null;
  official: { usd: number; plan: string; url: string; checkedAt: string } | null;
  quote: { cny: number; trustedCount: number; updatedAt: string | null } | null;
};

export type RelayOption = {
  id: number;
  name: string;
  priceNote: string;
  cacheRate: number | null;
  groups: { id: string; name: string; ratio: number; models: string[] | null }[];
};

export type CalculatorState = {
  plan: string;
  model: string;
  inputM: number;
  outputM: number;
  cacheHitRate: number;
  usdCny: number;
  relayId: number | null;
  groupId: string | null;
  groupRatio: number;
  rechargeCny: number;
  relayCacheRate: number | null;
};

export type RouteId = "official_subscription" | "account_quote" | "official_api" | "relay_api";
export type RouteResult = { id: RouteId; cny: number | null };
export type BreakEven =
  | { kind: "ok"; tokensM: number; targetId: RouteId; targetCny: number }
  | { kind: "never" | "no-usage" | "no-target" };

const PROVIDER_BY_BRAND: Record<string, ApiProvider> = { OpenAI: "OpenAI", Claude: "Anthropic", Gemini: "Google" };
const PROVIDER_KEYWORDS: Record<ApiProvider, RegExp> = {
  OpenAI: /gpt|codex|openai/i,
  Anthropic: /claude|opus|sonnet|kiro|\bcc\b/i,
  Google: /gemini/i,
};

export function toNonNegative(value: unknown, fallback = 0): number {
  if (value === null || value === undefined || value === "") return fallback;
  const number = typeof value === "number" ? value : Number(String(value).trim());
  return Number.isFinite(number) && number >= 0 ? number : fallback;
}

export function clampRate(value: unknown): number {
  const number = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(number)) return 0;
  return Math.min(1, Math.max(0, number));
}

function positiveNumber(value: string | null | undefined): number | null {
  if (value === null || value === undefined || value === "") return null;
  const number = Number(value);
  return Number.isFinite(number) && number > 0 ? number : null;
}

export function buildPlans(allCards: readonly ProductCard[], monthCards: readonly ProductCard[], slugs: readonly string[] = PLAN_SLUGS): CalculatorPlan[] {
  return slugs.flatMap((slug) => {
    const card = allCards.find((item) => item.slug === slug);
    const month = monthCards.find((item) => item.slug === slug);
    const base = card || month;
    if (!base) return [];
    const reference = card?.official_reference || month?.official_reference || null;
    const officialUsd = reference && reference.currency === "USD" && reference.billing_period === "month" ? positiveNumber(reference.price) : null;
    const quoteCny = month && month.trusted_offer_count > 0 && month.price_currency === "CNY" ? positiveNumber(month.lowest_price) : null;
    return [{
      slug,
      name: base.display_name,
      provider: PROVIDER_BY_BRAND[base.brand] || null,
      official: reference && officialUsd !== null ? { usd: officialUsd, plan: reference.plan, url: reference.url, checkedAt: reference.checked_at } : null,
      quote: month && quoteCny !== null ? { cny: quoteCny, trustedCount: month.trusted_offer_count, updatedAt: month.last_updated_at } : null,
    }];
  });
}

export function defaultModelForPlan(plan: CalculatorPlan | undefined): ApiModelPrice {
  const tier = plan && /pro-|max|20x|ultra/.test(plan.slug) ? "flagship" : "balanced";
  const provider = plan?.provider || "OpenAI";
  return API_MODEL_PRICES.find((model) => model.provider === provider && model.tier === tier)
    || API_MODEL_PRICES.find((model) => model.provider === provider)
    || API_MODEL_PRICES[0];
}

export function relayOptions(stations: readonly RelayStationPublic[]): RelayOption[] {
  return stations.map((station) => {
    const health = station.health;
    const measured = health && health.cache_sample_count_24h >= 3 && typeof health.cache_hit_rate_24h === "number" && Number.isFinite(health.cache_hit_rate_24h)
      ? clampRate(health.cache_hit_rate_24h / 100) : null;
    const groups = relayGroups(station).flatMap((group) => {
      const ratio = group.effective_ratio ?? group.ratio;
      return typeof ratio === "number" && Number.isFinite(ratio) && ratio >= 0
        ? [{ id: group.id, name: group.name, ratio, models: group.models ?? null }] : [];
    });
    return { id: station.id, name: station.name, priceNote: station.price_note || "", cacheRate: measured, groups };
  });
}

function groupSupportsModel(group: RelayOption["groups"][number], model: ApiModelPrice): boolean {
  const providerPattern = PROVIDER_KEYWORDS[model.provider];
  if (group.models !== null) {
    if (!group.models.length) return false;
    const norm = (value: string) => value.toLowerCase().replace(/[^a-z0-9]+/g, "");
    const targetNorm = norm(model.id);
    const familyTokens = model.id.toLowerCase().split(/[-_.]+/).filter((token) => token.length >= 3 && !/^\d+$/.test(token));
    const distinctToken = familyTokens.find((token) => !["gpt", "claude", "gemini"].includes(token));
    return group.models.some((id) => {
      const candidate = id.toLowerCase();
      if (norm(candidate) === targetNorm || candidate.includes(model.id.toLowerCase())) return true;
      if (distinctToken) return providerPattern.test(candidate) && candidate.includes(distinctToken);
      return false;
    });
  }
  return providerPattern.test(group.name);
}

function groupMatchesTarget(
  group: RelayOption["groups"][number],
  model: ApiModelPrice | null,
  providerPattern: RegExp
): boolean {
  if (model) return groupSupportsModel(group, model);
  if (group.models !== null) return group.models.some((id) => providerPattern.test(id));
  return providerPattern.test(group.name);
}

/** Lowest-ratio group matching the model (or provider); never auto-selects a group disclosed to exclude that model. */
export function defaultGroup(option: RelayOption, target: ApiModelPrice | ApiProvider) {
  const model = typeof target === "string" ? null : target;
  const provider = typeof target === "string" ? target : target.provider;
  const providerPattern = PROVIDER_KEYWORDS[provider];
  const matching = option.groups.filter((group) => groupMatchesTarget(group, model, providerPattern));
  if (matching.length) return matching.reduce((best, group) => (group.ratio < best.ratio ? group : best));
  if (option.groups.length === 1 && option.groups[0].models === null) {
    const onlyGroup = option.groups[0];
    const mentionsOtherProvider = (Object.entries(PROVIDER_KEYWORDS) as [ApiProvider, RegExp][]).some(
      ([otherProvider, pattern]) => otherProvider !== provider && pattern.test(onlyGroup.name)
    );
    if (!mentionsOtherProvider) return onlyGroup;
  }
  return null;
}

export function matchPreset(state: Pick<CalculatorState, "inputM" | "outputM" | "cacheHitRate">): UsagePreset | undefined {
  return USAGE_PRESETS.find((preset) => preset.inputM === state.inputM && preset.outputM === state.outputM && Math.abs(preset.cacheHitRate - state.cacheHitRate) < 1e-9);
}

/** Official API cost in USD for a month of usage; token amounts are in millions. */
export function apiUsdCost(usage: { inputM: number; outputM: number; cacheHitRate: number }, model: ApiModelPrice): number {
  const input = toNonNegative(usage.inputM);
  const output = toNonNegative(usage.outputM);
  const cached = input * clampRate(usage.cacheHitRate);
  return (input - cached) * model.inputUsdPerM + cached * model.cachedInputUsdPerM + output * model.outputUsdPerM;
}

/** A relay cannot cache more than the workload allows, nor more than it was measured to cache. */
export function effectiveRelayHitRate(usageHitRate: number, relayCacheRate: number | null): number {
  const usage = clampRate(usageHitRate);
  return relayCacheRate === null ? usage : Math.min(usage, clampRate(relayCacheRate));
}

export function computeRoutes(state: CalculatorState, plan: CalculatorPlan | undefined, model: ApiModelPrice): RouteResult[] {
  const usdCny = toNonNegative(state.usdCny, DEFAULT_USD_CNY);
  const relayUsage = { ...state, cacheHitRate: effectiveRelayHitRate(state.cacheHitRate, state.relayCacheRate) };
  return [
    { id: "official_subscription", cny: plan?.official ? plan.official.usd * usdCny : null },
    { id: "account_quote", cny: plan?.quote ? plan.quote.cny : null },
    { id: "official_api", cny: apiUsdCost(state, model) * usdCny },
    { id: "relay_api", cny: apiUsdCost(relayUsage, model) * toNonNegative(state.groupRatio, DEFAULT_GROUP_RATIO) * toNonNegative(state.rechargeCny, DEFAULT_RECHARGE_CNY) },
  ];
}

export function cheapestRoute(routes: readonly RouteResult[]): RouteId | null {
  let best: RouteResult | null = null;
  for (const route of routes) {
    if (route.cny === null || !Number.isFinite(route.cny)) continue;
    if (!best || route.cny < (best.cny as number)) best = route;
  }
  return best?.id ?? null;
}

/** Monthly token volume (millions, same input/output/cache mix) at which an API route costs as much as the cheapest subscription route. */
export function breakEven(routes: readonly RouteResult[], apiRoute: "official_api" | "relay_api", usage: { inputM: number; outputM: number }): BreakEven {
  const targets = routes.filter((route) => (route.id === "official_subscription" || route.id === "account_quote") && route.cny !== null && route.cny > 0);
  if (!targets.length) return { kind: "no-target" };
  const target = targets.reduce((best, route) => ((route.cny as number) < (best.cny as number) ? route : best));
  const totalM = toNonNegative(usage.inputM) + toNonNegative(usage.outputM);
  if (totalM <= 0) return { kind: "no-usage" };
  const api = routes.find((route) => route.id === apiRoute)?.cny ?? 0;
  if (!(api > 0)) return { kind: "never" };
  return { kind: "ok", tokensM: totalM * (target.cny as number) / api, targetId: target.id, targetCny: target.cny as number };
}

type ParamSource = URLSearchParams | Record<string, string | string[] | undefined>;

function read(params: ParamSource, key: string): string | undefined {
  if (params instanceof URLSearchParams) return params.get(key) ?? undefined;
  const value = params[key];
  return Array.isArray(value) ? value.at(-1) : value;
}

export function initialState(params: ParamSource, plans: readonly CalculatorPlan[], relays: readonly RelayOption[]): CalculatorState {
  const plan = plans.find((item) => item.slug === read(params, "plan")) || plans[0];
  const model = apiModelById(read(params, "model")) || defaultModelForPlan(plan);
  const preset = USAGE_PRESETS.find((item) => item.id === read(params, "preset")) || USAGE_PRESETS[0];
  const relay = relays.find((item) => String(item.id) === read(params, "relay")) || null;
  const requestedGroup = relay?.groups.find((group) => group.id === read(params, "group"));
  const group = relay ? requestedGroup || (read(params, "ratio") === undefined ? defaultGroup(relay, model) : null) : null;
  const rawRelayCache = read(params, "rcache");
  let relayCacheRate: number | null;
  if (rawRelayCache === "none") {
    relayCacheRate = null;
  } else {
    const parsedRelayCache = toNonNegative(rawRelayCache, Number.NaN);
    relayCacheRate = Number.isFinite(parsedRelayCache) ? clampRate(parsedRelayCache / 100) : relay?.cacheRate ?? null;
  }
  return {
    plan: plan?.slug || "",
    model: model.id,
    inputM: toNonNegative(read(params, "in"), preset.inputM),
    outputM: toNonNegative(read(params, "out"), preset.outputM),
    cacheHitRate: read(params, "hit") === undefined ? preset.cacheHitRate : clampRate(toNonNegative(read(params, "hit")) / 100),
    usdCny: toNonNegative(read(params, "fx"), DEFAULT_USD_CNY),
    relayId: relay?.id ?? null,
    groupId: group?.id ?? null,
    groupRatio: toNonNegative(read(params, "ratio"), group?.ratio ?? DEFAULT_GROUP_RATIO),
    rechargeCny: toNonNegative(read(params, "rc"), DEFAULT_RECHARGE_CNY),
    relayCacheRate,
  };
}

const round = (value: number, digits = 4) => String(Number(value.toFixed(digits)));

export function serializeState(state: CalculatorState): string {
  const params = new URLSearchParams({
    plan: state.plan,
    model: state.model,
    in: round(state.inputM),
    out: round(state.outputM),
    hit: round(state.cacheHitRate * 100, 2),
    fx: round(state.usdCny),
  });
  if (state.relayId !== null) params.set("relay", String(state.relayId));
  if (state.groupId) params.set("group", state.groupId);
  params.set("ratio", round(state.groupRatio, 6));
  params.set("rc", round(state.rechargeCny));
  if (state.relayCacheRate !== null) {
    params.set("rcache", round(state.relayCacheRate * 100, 2));
  } else if (state.relayId !== null) {
    params.set("rcache", "none");
  }
  return params.toString();
}

export function formatTokens(millions: number): string {
  const tokens = toNonNegative(millions) * 1_000_000;
  const trim = (value: number) => Number(value.toPrecision(3)).toLocaleString("zh-CN");
  if (tokens >= 100_000_000) return `${trim(tokens / 100_000_000)} 亿`;
  if (tokens >= 10_000) return `${trim(tokens / 10_000)} 万`;
  return trim(tokens);
}

export function formatCny(value: number | null): string {
  if (value === null || !Number.isFinite(value)) return "—";
  return `¥${value.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}
