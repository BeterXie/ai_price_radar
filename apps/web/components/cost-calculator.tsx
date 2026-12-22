"use client";

import Link from "next/link";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { ArrowDown } from "@phosphor-icons/react";
import { API_MODEL_PRICES, apiModelById, type ApiProvider } from "@/lib/api-model-prices";
import { createInterruptibleSpring, type SpringDriver } from "@/lib/spring";
import { LiquidGlassLayers } from "@/components/motion/liquid-glass";
import {
  DEFAULT_GROUP_RATIO, QUOTE_PERIOD, USAGE_PRESETS, apiUsdCost, breakEven, cheapestRoute, computeRoutes, defaultGroup, defaultModelForPlan,
  effectiveRelayHitRate, formatCny, formatTokens, matchPreset, serializeState,
  type BreakEven, type CalculatorPlan, type CalculatorState, type RelayOption, type RouteId,
} from "@/lib/cost-calculator";

const ROUTE_LABELS: Record<RouteId, string> = {
  official_subscription: "官方订阅",
  account_quote: "第三方账号",
  official_api: "官方 API",
  relay_api: "API 中转",
};
const PROVIDERS: ApiProvider[] = ["OpenAI", "Anthropic", "Google"];
const usd = (value: number) => `$${value.toLocaleString("en-US", { maximumFractionDigits: 2 })}`;
const plain = (value: number, digits = 4) => String(Number(value.toFixed(digits)));

function NumberField({ label, value, onChange, scale = 1, max, step = "any", suffix, nullable = false, placeholder }: {
  label: string; value: number | null; onChange: (value: number | null) => void; scale?: number; max?: number;
  step?: string; suffix?: string; nullable?: boolean; placeholder?: string;
}) {
  const id = useId();
  const shown = value === null ? "" : plain(value * scale);
  const [text, setText] = useState(shown);
  useEffect(() => {
    const parsed = text === "" ? null : Number(text) / scale;
    if (parsed !== value) setText(shown);
    // Only resync when the value changes from outside this field.
  }, [value]);
  const parsedDraft = text === "" ? null : Number(text);
  const invalid =
    text === ""
      ? !nullable
      : !Number.isFinite(parsedDraft) || (parsedDraft as number) < 0 || (max !== undefined && (parsedDraft as number) > max);
  return (
    <label htmlFor={id} className="grid gap-1.5 text-xs font-medium text-[color:var(--muted)]">
      {label}
      <span className="relative block">
        <input
          id={id}
          type="number"
          inputMode="decimal"
          min={0}
          max={max}
          step={step}
          value={text}
          placeholder={placeholder}
          aria-invalid={invalid || undefined}
          onChange={(event) => {
            const raw = event.target.value;
            setText(raw);
            if (raw === "") {
              if (nullable) onChange(null);
              return;
            }
            const number = Number(raw);
            if (!Number.isFinite(number) || number < 0) return;
            onChange(Math.min(max ?? Infinity, number) / scale);
          }}
          onBlur={() => {
            if (invalid) setText(shown);
          }}
          className={`field tabular-nums text-sm text-[color:var(--ink)] ${suffix ? "pr-12" : ""} ${invalid ? "border-[color:var(--danger)]" : ""}`}
        />
        {suffix ? <span className="pointer-events-none absolute inset-y-0 right-3 grid place-items-center text-xs text-[color:var(--muted)]">{suffix}</span> : null}
      </span>
    </label>
  );
}

function SelectField({ label, value, onChange, children }: { label: string; value: string; onChange: (value: string) => void; children: React.ReactNode }) {
  const id = useId();
  return (
    <label htmlFor={id} className="grid gap-1.5 text-xs font-medium text-[color:var(--muted)]">
      {label}
      <select id={id} value={value} onChange={(event) => onChange(event.target.value)} className="field text-sm text-[color:var(--ink)]">{children}</select>
    </label>
  );
}

function SpringCny({ value }: { value: number | null }) {
  const [shown, setShown] = useState<number | null>(value);
  const driverRef = useRef<SpringDriver | null>(null);

  useEffect(() => {
    if (value === null) {
      driverRef.current?.destroy();
      driverRef.current = null;
      setShown(null);
      return;
    }
    if (!driverRef.current) {
      setShown(Math.max(0, value));
      driverRef.current = createInterruptibleSpring(
        Math.max(0, value),
        (next) => setShown(Math.max(0, next)),
        { speed: 68, precision: 0.05 },
      );
    } else {
      driverRef.current.setTarget(Math.max(0, value));
    }
  }, [value]);

  useEffect(() => () => {
    driverRef.current?.destroy();
    driverRef.current = null;
  }, []);

  return <>{formatCny(shown)}</>;
}

function breakEvenText(result: BreakEven, route: string) {
  if (result.kind === "ok") return <>月用量超过约 <strong className="tabular-nums text-[color:var(--ink)]">{formatTokens(result.tokensM)}</strong> tokens 时，{route}比{ROUTE_LABELS[result.targetId]}（{formatCny(result.targetCny)}）更贵。</>;
  if (result.kind === "never") return <>{route}在当前设置下费用为 0，没有平衡点。</>;
  if (result.kind === "no-usage") return <>填写用量后计算{route}的平衡点。</>;
  return <>该套餐暂无订阅价或可比报价，无法计算平衡点。</>;
}

export function CostCalculator({ plans, relays, initial }: { plans: CalculatorPlan[]; relays: RelayOption[]; initial: CalculatorState }) {
  const [state, setState] = useState(initial);
  const plan = plans.find((item) => item.slug === state.plan);
  const model = apiModelById(state.model) || defaultModelForPlan(plan);
  const relay = relays.find((item) => item.id === state.relayId) || null;
  const routes = useMemo(() => computeRoutes(state, plan, model), [state, plan, model]);
  const cheapest = cheapestRoute(routes);
  const preset = matchPreset(state);
  const relayHit = effectiveRelayHitRate(state.cacheHitRate, state.relayCacheRate);
  const update = (patch: Partial<CalculatorState>) => setState((current) => ({ ...current, ...patch }));

  useEffect(() => {
    window.history.replaceState(window.history.state, "", `${window.location.pathname}?${serializeState(state)}`);
  }, [state]);

  function selectModel(modelId: string) {
    const next = apiModelById(modelId);
    if (!next) return;
    if (relay) {
      const group = defaultGroup(relay, next);
      update({
        model: next.id,
        groupId: group?.id ?? null,
        groupRatio: group ? group.ratio : DEFAULT_GROUP_RATIO,
      });
    } else {
      update({ model: next.id });
    }
  }

  function selectPlan(slug: string) {
    const next = plans.find((item) => item.slug === slug);
    if (!next) return;
    if (next.provider && next.provider !== model.provider) {
      const nextModel = defaultModelForPlan(next);
      if (relay) {
        const group = defaultGroup(relay, nextModel);
        update({
          plan: slug,
          model: nextModel.id,
          groupId: group?.id ?? null,
          groupRatio: group ? group.ratio : DEFAULT_GROUP_RATIO,
        });
      } else {
        update({ plan: slug, model: nextModel.id });
      }
    } else update({ plan: slug });
  }

  function selectRelay(value: string) {
    const next = relays.find((item) => String(item.id) === value) || null;
    if (!next) {
      update({ relayId: null, groupId: null, groupRatio: DEFAULT_GROUP_RATIO, relayCacheRate: null });
      return;
    }
    const group = defaultGroup(next, model);
    update({
      relayId: next.id,
      groupId: group?.id ?? null,
      groupRatio: group ? group.ratio : DEFAULT_GROUP_RATIO,
      relayCacheRate: next.cacheRate,
    });
  }

  function selectGroup(value: string) {
    const group = relay?.groups.find((item) => item.id === value);
    update(group ? { groupId: group.id, groupRatio: group.ratio } : { groupId: null });
  }

  const routeDetail: Record<RouteId, React.ReactNode> = {
    official_subscription: plan?.official
      ? <>{usd(plan.official.usd)} × {plain(state.usdCny)} · <a href={plan.official.url} target="_blank" rel="noreferrer" className="underline underline-offset-4">官方价格</a> 核对于 {plan.official.checkedAt}</>
      : "暂无官方月价",
    account_quote: plan?.quote
      ? <>1 个月主最低价 · {plan.quote.trustedCount} 条可比有货报价 · <Link href={`/products/${plan.slug}?period=${QUOTE_PERIOD}`} className="underline underline-offset-4">查看报价</Link></>
      : <>暂无可比有货的 1 个月报价{plan ? <> · <Link href={`/products/${plan.slug}`} className="underline underline-offset-4">查看全部报价</Link></> : null}</>,
    official_api: <>{model.name} · {usd(apiUsdCost(state, model))} × {plain(state.usdCny)}</>,
    relay_api: <>{relay ? `${relay.name}${relay.groups.find((group) => group.id === state.groupId) ? ` · ${relay.groups.find((group) => group.id === state.groupId)?.name}` : ""}` : "未选择中转站"} · {usd(apiUsdCost({ ...state, cacheHitRate: relayHit }, model))} × 倍率 {plain(state.groupRatio, 6)} × ¥{plain(state.rechargeCny)}/$1</>,
  };

  const relayBreakEven = breakEven(routes, "relay_api", state);
  const apiBreakEven = breakEven(routes, "official_api", state);

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] lg:items-start">
      <form className="grid gap-5" onSubmit={(event) => event.preventDefault()} aria-label="用量与价格设置">
        <fieldset className="surface-panel grid gap-4 p-4 sm:p-5">
          <legend className="sr-only">月用量</legend>
          <h2 className="text-base font-semibold">月用量</h2>
          <div className="flex flex-wrap gap-2" role="group" aria-label="用量预设">
            {USAGE_PRESETS.map((item) => (
              <button key={item.id} type="button" aria-pressed={preset?.id === item.id}
                onClick={() => update({ inputM: item.inputM, outputM: item.outputM, cacheHitRate: item.cacheHitRate })}
                className={`tactile min-h-10 rounded-[8px] border px-3 text-sm font-semibold ${preset?.id === item.id ? "border-[color:var(--ink)] bg-[color:var(--ink)] text-white" : "border-[color:var(--line-strong)] bg-[color:var(--panel)]"}`}>
                {item.label}
              </button>
            ))}
          </div>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
            <NumberField label="输入" suffix="百万" value={state.inputM} onChange={(value) => update({ inputM: value ?? 0 })} />
            <NumberField label="输出" suffix="百万" value={state.outputM} onChange={(value) => update({ outputM: value ?? 0 })} />
            <div className="col-span-2 sm:col-span-1"><NumberField label="缓存命中" suffix="%" scale={100} max={100} value={state.cacheHitRate} onChange={(value) => update({ cacheHitRate: value ?? 0 })} /></div>
          </div>
          <p className="text-xs text-[color:var(--muted)]">共 {formatTokens(state.inputM + state.outputM)} tokens / 月，其中缓存输入 {formatTokens(state.inputM * state.cacheHitRate)}</p>
        </fieldset>

        <fieldset className="surface-panel grid gap-4 p-4 sm:p-5">
          <legend className="sr-only">订阅与模型</legend>
          <h2 className="text-base font-semibold">订阅与模型</h2>
          <div className="grid gap-3 sm:grid-cols-2">
            <SelectField label="订阅套餐" value={state.plan} onChange={selectPlan}>
              {plans.map((item) => <option key={item.slug} value={item.slug}>{item.name}</option>)}
            </SelectField>
            <SelectField label="API 模型" value={model.id} onChange={selectModel}>
              {PROVIDERS.map((provider) => (
                <optgroup key={provider} label={provider}>
                  {API_MODEL_PRICES.filter((item) => item.provider === provider).map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
                </optgroup>
              ))}
            </SelectField>
          </div>
          <NumberField label="美元汇率（¥ / $1）" value={state.usdCny} onChange={(value) => update({ usdCny: value ?? 0 })} />
        </fieldset>

        <fieldset className="surface-panel grid gap-4 p-4 sm:p-5">
          <legend className="sr-only">API 中转</legend>
          <h2 className="text-base font-semibold">API 中转</h2>
          <SelectField label="中转站" value={state.relayId === null ? "" : String(state.relayId)} onChange={selectRelay}>
            <option value="">不指定，手动填写</option>
            {relays.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
          </SelectField>
          {relay && relay.groups.length ? (
            <SelectField label="分组" value={state.groupId ?? ""} onChange={selectGroup}>
              <option value="">手动填写倍率</option>
              {relay.groups.map((group) => <option key={group.id} value={group.id}>{group.name} · {plain(group.ratio, 6)}×</option>)}
            </SelectField>
          ) : null}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
            <NumberField label="分组倍率" suffix="×" value={state.groupRatio} onChange={(value) => update({ groupRatio: value ?? 0, groupId: null })} />
            <NumberField label="充值（¥ / $1 额度）" value={state.rechargeCny} onChange={(value) => update({ rechargeCny: value ?? 0 })} />
            <div className="col-span-2 sm:col-span-1"><NumberField label="中转缓存率" suffix="%" scale={100} max={100} nullable placeholder="不限" value={state.relayCacheRate} onChange={(value) => update({ relayCacheRate: value })} /></div>
          </div>
          {relay ? (
            <p className="text-xs leading-5 text-[color:var(--muted)]">
              {relay.cacheRate !== null ? `近 24h 实测重复输入缓存率 ${plain(relay.cacheRate * 100, 2)}%` : "暂无缓存实测"}
              {relay.priceNote ? ` · 站方说明：${relay.priceNote}` : ""}
            </p>
          ) : null}
        </fieldset>
      </form>

      <section aria-labelledby="cost-results" className="grid gap-4 lg:sticky lg:top-24">
        <h2 id="cost-results" className="text-base font-semibold">每月费用估算</h2>
        <ul className="grid gap-3">
          {routes.map((route) => {
            const best = route.id === cheapest;
            return (
              <li key={route.id} className={`surface-panel grid gap-1.5 p-4 transition-[border-color,box-shadow] duration-200 ${best ? "border-[color:var(--success)] shadow-[inset_0_0_0_1px_var(--success)]" : ""}`}>
                <div className="flex items-center justify-between gap-3">
                  <span className="flex items-center gap-2 text-sm font-semibold">
                    {ROUTE_LABELS[route.id]}
                    {best ? <span className="status-pill status-success cost-best-badge">最低</span> : null}
                  </span>
                  <span className={`tabular-nums text-xl font-bold tracking-tight ${route.cny === null ? "text-[color:var(--muted)]" : ""}`}><SpringCny value={route.cny} /></span>
                </div>
                <p className="text-xs leading-5 text-[color:var(--muted)] [overflow-wrap:anywhere]">{routeDetail[route.id]}</p>
              </li>
            );
          })}
        </ul>
        <div className="evidence-callout grid gap-2 text-sm leading-6 text-[color:var(--muted)]">
          <p>{breakEvenText(relayBreakEven, "API 中转")}</p>
          <p>{breakEvenText(apiBreakEven, "官方 API")}</p>
        </div>
        <p className="text-xs leading-5 text-[color:var(--muted)]">
          订阅有用量上限，超出部分无法用月费覆盖。API 价格为 {model.name} {model.scope}（输入 {usd(model.inputUsdPerM)} / 缓存 {usd(model.cachedInputUsdPerM)} / 输出 {usd(model.outputUsdPerM)} 每百万 tokens），
          <a href={model.sourceUrl} target="_blank" rel="noreferrer" className="underline underline-offset-4">{model.provider} 官方定价</a> 核对于 {model.checkedAt}；未计缓存写入、长上下文加价与税费。
        </p>
      </section>

      {cheapest ? (() => {
        const bestRoute = routes.find((r) => r.id === cheapest);
        if (!bestRoute || bestRoute.cny === null) return null;
        return (
          <aside className="cost-mobile-dock lg-chrome" aria-label="当前最优方案摘要">
            <LiquidGlassLayers variant="compact" cornerRadius={18} displacementScale={20} aberrationIntensity={1.0} />
            <div className="min-w-0">
              <div className="flex items-center gap-2 text-xs text-[color:var(--muted)]">
                <span>当前最省</span>
                <span className="status-pill status-success !py-0.5 !text-[10px]">{ROUTE_LABELS[bestRoute.id]}</span>
              </div>
              <p className="tabular-nums text-lg font-bold tracking-tight text-[color:var(--ink)]">
                <SpringCny value={bestRoute.cny} />
                <span className="ml-1 text-xs font-normal text-[color:var(--muted)]">/ 月</span>
              </p>
            </div>
            <a href="#cost-results" className="button-primary !min-h-9 !px-3.5 text-xs shrink-0">
              查看对比 <ArrowDown size={13} weight="bold" aria-hidden="true" />
            </a>
          </aside>
        );
      })() : null}
    </div>
  );
}
