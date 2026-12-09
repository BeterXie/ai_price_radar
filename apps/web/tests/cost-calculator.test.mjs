import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { API_MODEL_PRICES, apiModelById } from "../lib/api-model-prices.ts";
import {
  USAGE_PRESETS, apiUsdCost, breakEven, buildPlans, cheapestRoute, clampRate, computeRoutes, defaultGroup,
  defaultModelForPlan, effectiveRelayHitRate, formatCny, formatTokens, initialState, matchPreset, relayOptions,
  serializeState, toNonNegative,
} from "../lib/cost-calculator.ts";
import { CostCalculator } from "../components/cost-calculator.tsx";

const card = (slug, patch = {}) => ({
  slug, platform: "OpenAI", brand: "OpenAI", display_name: slug, subtitle: "", product_type: "", price_currency: "CNY",
  lowest_price: null, related_lowest_price: null, offer_count: 1, in_stock_count: 1, comparable_offer_count: 1,
  trusted_offer_count: 0, median_price: null, source_count: 1, data_quality_score: 0, data_quality_label: "",
  official_reference: null, last_updated_at: "2026-12-09T00:00:00Z", tags: [], ...patch,
});
const reference = (price, patch = {}) => ({ provider: "OpenAI", plan: "ChatGPT Plus", price, currency: "USD", billing_period: "month", url: "https://help.openai.com/x", checked_at: "2026-07-29", note: "", ...patch });
const model = { id: "m", provider: "OpenAI", name: "M", tier: "balanced", inputUsdPerM: 2, cachedInputUsdPerM: 0.1, outputUsdPerM: 10, scope: "", sourceUrl: "https://example.com", checkedAt: "2026-12-09" };
const station = (id, patch = {}) => ({
  id, name: `R${id}`, url: "", tagline: "", description: "", supported_models: [], groups: [], price_note: "¥1=$1", billing_note: "",
  tags: [], is_sponsored: false, click_count: 0, updated_at: null,
  model_catalog: { status: "ok", checked_at: null, synced_at: null, models: [], truncated: false, group_catalog: { status: "ok", source: "public_pricing", checked_at: null, synced_at: null, groups: [] } },
  ...patch,
});
const plan = { slug: "chatgpt-plus", name: "ChatGPT Plus", provider: "OpenAI", official: { usd: 20, plan: "ChatGPT Plus", url: "https://help.openai.com/x", checkedAt: "2026-07-29" }, quote: { cny: 50, trustedCount: 3, updatedAt: null } };
const state = (patch = {}) => ({ plan: "chatgpt-plus", model: "m", inputM: 10, outputM: 1, cacheHitRate: 0, usdCny: 7, relayId: null, groupId: null, groupRatio: 1, rechargeCny: 1, relayCacheRate: null, ...patch });

test("every curated API model has a positive price, official source and checked date", () => {
  assert.ok(API_MODEL_PRICES.length >= 3);
  const hosts = { OpenAI: "developers.openai.com", Anthropic: "platform.claude.com", Google: "aistudio.google.com" };
  for (const item of API_MODEL_PRICES) {
    assert.ok(item.inputUsdPerM > 0 && item.outputUsdPerM > 0 && item.cachedInputUsdPerM > 0, item.id);
    assert.ok(item.cachedInputUsdPerM < item.inputUsdPerM, item.id);
    assert.equal(new URL(item.sourceUrl).host, hosts[item.provider], item.id);
    assert.match(item.checkedAt, /^\d{4}-\d{2}-\d{2}$/);
  }
  assert.equal(new Set(API_MODEL_PRICES.map((item) => item.id)).size, API_MODEL_PRICES.length);
  assert.equal(apiModelById("missing"), undefined);
});

test("number guards reject negatives, NaN and blanks; cache rate is clamped to 0-1", () => {
  assert.equal(toNonNegative("12.5"), 12.5);
  assert.equal(toNonNegative("-1", 3), 3);
  assert.equal(toNonNegative("abc", 3), 3);
  assert.equal(toNonNegative("", 3), 3);
  assert.equal(toNonNegative(Infinity, 3), 3);
  assert.equal(toNonNegative(0, 3), 0);
  assert.equal(clampRate(-0.2), 0);
  assert.equal(clampRate(1.4), 1);
  assert.equal(clampRate(Number.NaN), 0);
  assert.equal(clampRate(0.35), 0.35);
});

test("API cost splits input into cached and uncached parts", () => {
  assert.equal(apiUsdCost({ inputM: 10, outputM: 1, cacheHitRate: 0 }, model), 30);
  assert.equal(apiUsdCost({ inputM: 10, outputM: 1, cacheHitRate: 1 }, model), 11);
  assert.ok(Math.abs(apiUsdCost({ inputM: 10, outputM: 0, cacheHitRate: 0.9 }, model) - (1 * 2 + 9 * 0.1)) < 1e-9);
  assert.equal(apiUsdCost({ inputM: 0, outputM: 0, cacheHitRate: 0.5 }, model), 0);
  // Out-of-range or invalid usage cannot produce negative cost.
  assert.equal(apiUsdCost({ inputM: 10, outputM: -5, cacheHitRate: 3 }, model), 1);
  assert.equal(apiUsdCost({ inputM: Number.NaN, outputM: 1, cacheHitRate: 0 }, model), 10);
});

test("presets are matched exactly and every preset is a valid usage", () => {
  for (const preset of USAGE_PRESETS) {
    assert.ok(preset.inputM >= 0 && preset.outputM >= 0 && preset.cacheHitRate >= 0 && preset.cacheHitRate <= 1);
    assert.equal(matchPreset(preset), preset);
  }
  assert.equal(matchPreset({ inputM: 1, outputM: 1, cacheHitRate: 0 }), undefined);
  const agent = USAGE_PRESETS.find((preset) => preset.id === "agent");
  assert.ok(agent.inputM > USAGE_PRESETS.find((preset) => preset.id === "chat").inputM);
});

test("plans only use trusted CNY monthly quotes and USD monthly official references", () => {
  const all = [
    card("chatgpt-plus", { official_reference: reference("20.00"), lowest_price: "3.00", trusted_offer_count: 9 }),
    card("claude-pro", { brand: "Claude", official_reference: reference("20.00", { billing_period: "year" }) }),
    card("gemini-pro", { brand: "Gemini", official_reference: reference(null) }),
  ];
  const month = [
    card("chatgpt-plus", { lowest_price: "49.90", related_lowest_price: "1.00", trusted_offer_count: 4 }),
    card("claude-pro", { brand: "Claude", lowest_price: null, related_lowest_price: "5.00", trusted_offer_count: 0 }),
    card("gemini-pro", { brand: "Gemini", lowest_price: "9.00", trusted_offer_count: 2, price_currency: "USD" }),
    card("unlisted", { lowest_price: "1.00", trusted_offer_count: 1 }),
  ];
  const plans = buildPlans(all, month, ["chatgpt-plus", "claude-pro", "gemini-pro", "claude-max-5x"]);
  assert.deepEqual(plans.map((item) => item.slug), ["chatgpt-plus", "claude-pro", "gemini-pro"]);
  assert.equal(plans[0].official.usd, 20);
  assert.equal(plans[0].quote.cny, 49.9, "monthly scoped quote, not the all-period lowest");
  assert.equal(plans[0].quote.trustedCount, 4);
  assert.equal(plans[1].official, null, "yearly reference is not a monthly price");
  assert.equal(plans[1].quote, null, "related (non-comparable) lowest price is never used");
  assert.equal(plans[2].official, null);
  assert.equal(plans[2].quote, null, "non-CNY quote is not used");
  assert.equal(plans[1].provider, "Anthropic");
  assert.equal(plans[2].provider, "Google");
  assert.deepEqual(buildPlans([], []), []);
});

test("default model follows the plan's provider and tier", () => {
  assert.equal(defaultModelForPlan({ slug: "chatgpt-plus", provider: "OpenAI" }).tier, "balanced");
  assert.equal(defaultModelForPlan({ slug: "chatgpt-pro-200", provider: "OpenAI" }).tier, "flagship");
  assert.equal(defaultModelForPlan({ slug: "claude-pro-20x", provider: "Anthropic" }).provider, "Anthropic");
  assert.equal(defaultModelForPlan({ slug: "claude-pro-20x", provider: "Anthropic" }).tier, "flagship");
  assert.equal(defaultModelForPlan({ slug: "gemini-pro", provider: "Google" }).provider, "Google");
  assert.ok(defaultModelForPlan(undefined));
});

test("routes convert subscription, quote, official API and relay costs", () => {
  const routes = computeRoutes(state({ groupRatio: 0.2, rechargeCny: 1 }), plan, model);
  const byId = Object.fromEntries(routes.map((route) => [route.id, route.cny]));
  assert.equal(byId.official_subscription, 140);
  assert.equal(byId.account_quote, 50);
  assert.equal(byId.official_api, 210);
  assert.ok(Math.abs(byId.relay_api - 6) < 1e-9);
  assert.equal(cheapestRoute(routes), "relay_api");
});

test("missing prices stay missing instead of becoming zero", () => {
  const routes = computeRoutes(state(), { ...plan, official: null, quote: null }, model);
  assert.equal(routes.find((route) => route.id === "official_subscription").cny, null);
  assert.equal(routes.find((route) => route.id === "account_quote").cny, null);
  assert.equal(cheapestRoute(routes), "relay_api");
  assert.equal(computeRoutes(state(), undefined, model)[0].cny, null);
  assert.equal(cheapestRoute([{ id: "official_api", cny: null }]), null);
  assert.deepEqual(breakEven(routes, "relay_api", state()), { kind: "no-target" });
});

test("relay ratio and recharge rate edge cases", () => {
  const relay = (patch) => computeRoutes(state(patch), plan, model).find((route) => route.id === "relay_api").cny;
  assert.equal(relay({ groupRatio: 0 }), 0, "free group");
  assert.equal(relay({ rechargeCny: 0 }), 0);
  assert.equal(relay({ groupRatio: 2, rechargeCny: 7 }), 30 * 2 * 7);
  assert.equal(relay({ groupRatio: -1 }), 30, "negative ratio falls back to 1");
  assert.equal(relay({ rechargeCny: Number.NaN }), 30, "invalid recharge falls back to ¥1/$1");
  assert.equal(computeRoutes(state({ usdCny: -3 }), plan, model)[0].cny, 20 * 6.7, "invalid fx falls back to default");
});

test("relay cache rate caps the workload hit rate and stays within 0-1", () => {
  assert.equal(effectiveRelayHitRate(0.9, null), 0.9);
  assert.equal(effectiveRelayHitRate(0.9, 0.5), 0.5);
  assert.equal(effectiveRelayHitRate(0.2, 0.95), 0.2);
  assert.equal(effectiveRelayHitRate(1.5, 2), 1);
  assert.equal(effectiveRelayHitRate(-1, 0.5), 0);
  const routes = computeRoutes(state({ cacheHitRate: 1, relayCacheRate: 0 }), plan, model);
  assert.equal(routes.find((route) => route.id === "relay_api").cny, 30);
  assert.equal(routes.find((route) => route.id === "official_api").cny, 11 * 7);
});

test("break-even volume scales the current mix to the cheapest subscription route", () => {
  const routes = computeRoutes(state({ groupRatio: 0.2 }), plan, model);
  const relay = breakEven(routes, "relay_api", state());
  assert.equal(relay.kind, "ok");
  assert.equal(relay.targetId, "account_quote");
  assert.equal(relay.targetCny, 50);
  // ¥6 for 11M tokens → ¥50 at 11 × 50 / 6 M tokens.
  assert.ok(Math.abs(relay.tokensM - 11 * 50 / 6) < 1e-9);
  const scaled = computeRoutes(state({ inputM: 10 * relay.tokensM / 11, outputM: relay.tokensM / 11, groupRatio: 0.2 }), plan, model);
  assert.ok(Math.abs(scaled.find((route) => route.id === "relay_api").cny - 50) < 1e-9);
  const official = breakEven(routes, "official_api", state());
  assert.ok(official.kind === "ok" && official.tokensM < 11, "official API is already above the subscription");
  assert.deepEqual(breakEven(computeRoutes(state({ inputM: 0, outputM: 0 }), plan, model), "relay_api", { inputM: 0, outputM: 0 }), { kind: "no-usage" });
  assert.deepEqual(breakEven(computeRoutes(state({ groupRatio: 0 }), plan, model), "relay_api", state()), { kind: "never" });
});

test("relay options only expose measured cache rates and usable group ratios", () => {
  const options = relayOptions([
    station(1, {
      health: { cache_hit_rate_24h: 94.92, cache_sample_count_24h: 5 },
      groups: [{ id: "manual", name: "Claude", ratio: 1.3, models: null }],
      model_catalog: { group_catalog: { source: "key_billing", groups: [
        { id: "auto", name: "GPT", ratio: 0.2, effective_ratio: 0.12, models: null },
        { id: "unknown", name: "未知", ratio: null, models: null },
      ] } },
    }),
    station(2, { health: { cache_hit_rate_24h: 90, cache_sample_count_24h: 2 } }),
    station(3),
  ]);
  assert.ok(Math.abs(options[0].cacheRate - 0.9492) < 1e-9);
  assert.deepEqual(options[0].groups.map((group) => [group.id, group.ratio]), [["auto", 0.12], ["manual", 1.3]]);
  assert.equal(options[1].cacheRate, null, "fewer than 3 samples");
  assert.equal(options[2].cacheRate, null);
  assert.deepEqual(options[2].groups, []);
});

test("default relay group matches the model provider and never guesses among unrelated groups", () => {
  const option = { id: 1, name: "R", priceNote: "", cacheRate: null, groups: [
    { id: "cn", name: "国模", ratio: 0.01, models: null },
    { id: "gpt-a", name: "GPT 稳定", ratio: 0.3, models: null },
    { id: "gpt-b", name: "Codex 特惠", ratio: 0.1, models: null },
    { id: "c", name: "Max 组", ratio: 1, models: ["claude-opus-5.5"] },
    { id: "sonnet-only", name: "Sonnet 省钱", ratio: 0.4, models: ["claude-sonnet-5.5"] },
  ] };
  const opus = apiModelById("claude-opus-5.5");
  const sonnet = apiModelById("claude-sonnet-5.5");
  const gemini = apiModelById("gemini-4-neon");
  assert.equal(defaultGroup(option, "OpenAI").id, "gpt-b");
  assert.equal(defaultGroup(option, "Anthropic").id, "sonnet-only");
  assert.equal(defaultGroup(option, opus).id, "c", "Opus should not select a Sonnet-only group");
  assert.equal(defaultGroup(option, sonnet).id, "sonnet-only");
  assert.equal(defaultGroup(option, "Google"), null);
  assert.equal(defaultGroup(option, gemini), null);
  assert.equal(defaultGroup({ ...option, groups: [option.groups[0]] }, "Google").id, "cn");
  assert.equal(defaultGroup({ ...option, groups: [option.groups[3]] }, gemini), null, "single group disclosed for another model/provider must not auto-select");
  assert.equal(defaultGroup({ ...option, groups: [{ id: "only-claude", name: "Claude 专属", ratio: 0.8, models: null }] }, gemini), null, "single group named for another provider must not auto-select");
  assert.equal(defaultGroup({ ...option, groups: [option.groups[4]] }, { ...opus, id: "claude-5" }), null, "model without distinct token must not match an unrelated model in the same provider");
  assert.equal(defaultGroup({ ...option, groups: [] }, "OpenAI"), null);
});

test("URL state round-trips and rejects invalid values", () => {
  const plans = [plan, { ...plan, slug: "claude-pro", name: "Claude Pro", provider: "Anthropic" }];
  const relays = relayOptions([station(7, { health: { cache_hit_rate_24h: 80, cache_sample_count_24h: 4 }, groups: [{ id: "g", name: "Claude", ratio: 0.5, models: null }] })]);
  const defaults = initialState({}, plans, relays);
  assert.equal(defaults.plan, "chatgpt-plus");
  assert.equal(defaults.model, defaultModelForPlan(plan).id);
  assert.equal(defaults.inputM, USAGE_PRESETS[0].inputM);
  assert.equal(defaults.relayId, null);
  assert.equal(defaults.rechargeCny, 1);

  const preset = initialState({ preset: "agent", plan: "claude-pro" }, plans, relays);
  assert.equal(preset.inputM, 400);
  assert.equal(preset.model.startsWith("claude"), true);

  const withRelay = initialState({ plan: "claude-pro", relay: "7" }, plans, relays);
  assert.equal(withRelay.groupId, "g");
  assert.equal(withRelay.groupRatio, 0.5);
  assert.equal(withRelay.relayCacheRate, 0.8);

  const custom = { ...withRelay, inputM: 123.4, outputM: 5, cacheHitRate: 0.75, usdCny: 7.1, groupRatio: 0.33, rechargeCny: 1.2, relayCacheRate: 0.6 };
  assert.deepEqual(initialState(new URLSearchParams(serializeState(custom)), plans, relays), custom);

  const clearedCache = { ...withRelay, relayCacheRate: null };
  const serializedCleared = serializeState(clearedCache);
  assert.match(serializedCleared, /rcache=none/);
  assert.equal(initialState(new URLSearchParams(serializedCleared), plans, relays).relayCacheRate, null, "explicit rcache=none overrides relay default measured cache rate");

  const bad = initialState({ plan: "nope", model: "nope", in: "-5", out: "x", hit: "250", fx: "-1", relay: "999", ratio: "-2", rc: "abc", rcache: "-10" }, plans, relays);
  assert.equal(bad.plan, "chatgpt-plus");
  assert.equal(bad.model, defaultModelForPlan(plan).id);
  assert.equal(bad.inputM, USAGE_PRESETS[0].inputM);
  assert.equal(bad.outputM, USAGE_PRESETS[0].outputM);
  assert.equal(bad.cacheHitRate, 1);
  assert.equal(bad.usdCny, 6.7);
  assert.equal(bad.relayId, null);
  assert.equal(bad.groupRatio, 1);
  assert.equal(bad.rechargeCny, 1);
  assert.equal(bad.relayCacheRate, null, "invalid rcache means no cap");
  assert.equal(initialState({}, [], []).plan, "");
});

test("formatters", () => {
  assert.equal(formatTokens(400), "4 亿");
  assert.equal(formatTokens(2.5), "250 万");
  assert.equal(formatTokens(0.001), "1,000");
  assert.equal(formatTokens(0), "0");
  assert.equal(formatCny(null), "—");
  assert.equal(formatCny(1234.5), "¥1,234.50");
});

test("calculator renders all routes, highlights the cheapest and never claims unlimited subscriptions", () => {
  const html = renderToStaticMarkup(createElement(CostCalculator, { plans: [plan], relays: [], initial: state({ model: API_MODEL_PRICES[1].id, groupRatio: 0.1 }) }));
  for (const label of ["官方订阅", "第三方账号", "官方 API", "API 中转"]) assert.match(html, new RegExp(label));
  assert.equal((html.match(/>最低</g) || []).length, 1);
  assert.match(html, /订阅有用量上限/);
  assert.doesNotMatch(html, /无限/);
  assert.match(html, /href="\/products\/chatgpt-plus\?period=one_month"/);
  const missing = renderToStaticMarkup(createElement(CostCalculator, { plans: [{ ...plan, official: null, quote: null }], relays: [], initial: state() }));
  assert.match(missing, /暂无官方月价/);
  assert.match(missing, /暂无可比有货的 1 个月报价/);
});
