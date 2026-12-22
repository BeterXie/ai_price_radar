import Link from "next/link";
import { CaretDown, Check, SlidersHorizontal, X } from "@phosphor-icons/react/ssr";
import { SearchBox } from "@/components/search-box";
import { CatalogScrollNav } from "@/components/catalog-scroll-nav";
import { SlidingGroup } from "@/components/motion/sliding-segments";
import { FilterDisclosureBehavior, OfferPricePresets, OfferSortControl } from "@/components/offer-filter-enhancer";
import { buildFilterHref, SORT_OPTIONS } from "@/lib/search";

export type OfferFilterValues = {
  comparable: string;
  in_stock: string;
  warranty: string;
  delivery_type: string;
  period: string;
  auto_delivery: string;
  updated_within_hours: string;
  min_price: string;
  max_price: string;
  exclude?: string;
  sort?: string;
};

const DELIVERY_OPTIONS: readonly [string, string][] = [
  ["", "全部交付形态"],
  ["account", "账号（成品 / 半成品）"],
  ["subscription_recharge", "订阅 / 直充 / 代充"],
  ["finished_account", "成品账号"],
  ["semi_finished_account", "半成品账号"],
  ["team_seat", "团队席位"],
  ["card_code", "卡密 / 兑换码"],
  ["api_credit", "API 额度"],
  ["relay_api", "中转 / 反代"],
  ["shared_pool", "共享号池"],
  ["trial_account", "体验 / 日抛"],
  ["verification_service", "验证辅助"],
  ["virtual_card", "虚拟卡"],
  ["gift_card", "礼品卡"],
  ["hosting_service", "服务器租用"],
  ["unknown", "形态未知"],
];

const QUICK_DELIVERY_OPTIONS = [
  ["", "全部"],
  ["account", "账号"],
  ["subscription_recharge", "代充"],
] as const;

const PERIOD_OPTIONS: readonly [string, string][] = [
  ["", "全部期限"], ["one_day", "1 天"], ["one_week", "1 周"], ["fifteen_days", "15 天"], ["one_month", "1 个月"],
  ["three_months", "3 个月"], ["six_months", "6 个月"], ["one_year", "1 年"], ["unknown", "期限未知"],
];

const WARRANTY_LABELS_MAP: Record<string, string> = {
  covered: "有质保",
  none: "无质保",
  unknown: "质保未知",
};

const UPDATED_LABELS_MAP: Record<string, string> = {
  "6": "6 小时内",
  "24": "24 小时内",
  "72": "3 天内",
  "168": "7 天内",
};

const PRICE_PRESETS: readonly { label: string; min: string; max: string }[] = [
  { label: "≤ ¥20", min: "", max: "20" },
  { label: "¥20–50", min: "20", max: "50" },
  { label: "¥50–150", min: "50", max: "150" },
  { label: "¥150+", min: "150", max: "" },
];

const DELIVERY_LABEL_BY_VALUE = Object.fromEntries(DELIVERY_OPTIONS);
const PERIOD_LABEL_BY_VALUE = Object.fromEntries(PERIOD_OPTIONS);
const SORT_LABEL_BY_VALUE = Object.fromEntries(SORT_OPTIONS.map((opt) => [opt.value, opt.label]));

function FilterForm({
  action,
  values,
  hiddenFields,
}: {
  action: string;
  values: OfferFilterValues;
  hiddenFields: Record<string, string>;
}) {
  return (
    <form action={action} method="get" className="offer-filter-form surface-panel p-4">
      {Object.entries(hiddenFields).map(([name, value]) => <input key={name} type="hidden" name={name} value={value} />)}
      {values.sort ? <input type="hidden" name="sort" value={values.sort} /> : null}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
        <label className="offer-filter-label">比较范围
          <select name="comparable" defaultValue={values.comparable} className="field mt-1.5 text-sm">
            <option value="true">仅可直接比较</option><option value="false">包含相关商品</option>
          </select>
        </label>
        <label className="offer-filter-label">交付形态
          <select name="delivery_type" defaultValue={values.delivery_type} className="field mt-1.5 text-sm">
            {DELIVERY_OPTIONS.map(([value, label]) => <option key={value || "all"} value={value}>{label}</option>)}
          </select>
        </label>
        <label className="offer-filter-label">服务期限
          <select name="period" defaultValue={values.period} className="field mt-1.5 text-sm">
            {PERIOD_OPTIONS.map(([value, label]) => <option key={value || "all"} value={value}>{label}</option>)}
          </select>
        </label>
        <label className="offer-filter-label">质保
          <select name="warranty" defaultValue={values.warranty} className="field mt-1.5 text-sm">
            <option value="">全部质保状态</option><option value="covered">有质保</option><option value="none">无质保</option><option value="unknown">质保未知</option>
          </select>
        </label>
        <label className="offer-filter-label">发货方式
          <select name="auto_delivery" defaultValue={values.auto_delivery} className="field mt-1.5 text-sm">
            <option value="">全部</option><option value="true">自动发货</option><option value="false">人工交付</option>
          </select>
        </label>
        <label className="offer-filter-label">更新时间
          <select name="updated_within_hours" defaultValue={values.updated_within_hours} className="field mt-1.5 text-sm">
            <option value="">全部更新时间</option><option value="6">6 小时内</option><option value="24">24 小时内</option><option value="72">3 天内</option><option value="168">7 天内</option>
          </select>
        </label>
      </div>
      <div className="offer-filter-secondary mt-3 flex flex-wrap items-end gap-3 border-t border-[color:var(--line)] pt-3">
        <div className="flex flex-wrap items-end gap-2">
          <label className="offer-filter-label">价格区间
            <span className="mt-1.5 flex items-center gap-1.5">
              <span className="flex min-h-10 w-24 items-center rounded-[8px] border border-[color:var(--line-strong)] bg-[color:var(--panel)] px-2.5"><span className="text-[color:var(--muted)]">¥</span><input name="min_price" type="number" min="0" step="0.01" placeholder="最低" defaultValue={values.min_price} inputMode="decimal" aria-label="价格下限" className="w-full bg-transparent py-2 pl-1 text-sm outline-none" /></span>
              <span className="text-[color:var(--muted)]">–</span>
              <span className="flex min-h-10 w-24 items-center rounded-[8px] border border-[color:var(--line-strong)] bg-[color:var(--panel)] px-2.5"><span className="text-[color:var(--muted)]">¥</span><input name="max_price" type="number" min="0" step="0.01" placeholder="最高" defaultValue={values.max_price} inputMode="decimal" aria-label="价格上限" className="w-full bg-transparent py-2 pl-1 text-sm outline-none" /></span>
            </span>
          </label>
          <OfferPricePresets presets={PRICE_PRESETS} initialMin={values.min_price} initialMax={values.max_price} />
        </div>
        <label className="offer-filter-label offer-exclude-field">排除标题词
          <input
            name="exclude"
            type="text"
            maxLength={120}
            defaultValue={values.exclude || ""}
            placeholder="如 拼车, 共享"
            className="field mt-1.5 min-h-10 text-sm"
          />
        </label>
        <label className="mb-1.5 flex min-h-10 items-center gap-2 text-sm text-[color:var(--ink)]"><input type="checkbox" name="in_stock" value="true" defaultChecked={values.in_stock === "true"} className="h-4 w-4 accent-[color:var(--brand-strong)]" />仅看有货</label>
        <button type="submit" className="button-primary tactile ml-auto">应用筛选</button>
      </div>
    </form>
  );
}

type ActiveChip = {
  key: string;
  label: string;
  removeUpdates: Record<string, string | null>;
};

function formatPriceChipLabel(minPrice: string, maxPrice: string): string {
  if (minPrice && maxPrice) return `¥${minPrice}–${maxPrice}`;
  if (minPrice) return `≥ ¥${minPrice}`;
  return `≤ ¥${maxPrice}`;
}

function buildActiveChips(values: OfferFilterValues, closeComparableValue: string | null): ActiveChip[] {
  const chips: ActiveChip[] = [];
  if (values.in_stock === "true") chips.push({ key: "in_stock", label: "仅看有货", removeUpdates: { in_stock: null } });
  if (values.comparable === "false") chips.push({ key: "comparable", label: "含相关商品", removeUpdates: { comparable: closeComparableValue } });
  if (values.delivery_type) {
    chips.push({
      key: "delivery_type",
      label: DELIVERY_LABEL_BY_VALUE[values.delivery_type] || values.delivery_type,
      removeUpdates: { delivery_type: null },
    });
  }
  if (values.period) {
    chips.push({
      key: "period",
      label: PERIOD_LABEL_BY_VALUE[values.period] || values.period,
      removeUpdates: { period: null },
    });
  }
  if (values.warranty) {
    chips.push({
      key: "warranty",
      label: WARRANTY_LABELS_MAP[values.warranty] || values.warranty,
      removeUpdates: { warranty: null },
    });
  }
  if (values.auto_delivery === "true") chips.push({ key: "auto_delivery", label: "自动发货", removeUpdates: { auto_delivery: null } });
  else if (values.auto_delivery === "false") chips.push({ key: "auto_delivery", label: "人工交付", removeUpdates: { auto_delivery: null } });
  if (values.updated_within_hours) {
    chips.push({
      key: "updated_within_hours",
      label: UPDATED_LABELS_MAP[values.updated_within_hours] || `${values.updated_within_hours} 小时内`,
      removeUpdates: { updated_within_hours: null },
    });
  }
  if (values.min_price || values.max_price) {
    chips.push({
      key: "price",
      label: formatPriceChipLabel(values.min_price, values.max_price),
      removeUpdates: { min_price: null, max_price: null },
    });
  }
  if (values.exclude) {
    chips.push({ key: "exclude", label: `排除: ${values.exclude}`, removeUpdates: { exclude: null } });
  }
  if (values.sort && SORT_LABEL_BY_VALUE[values.sort]) {
    chips.push({ key: "sort", label: `排序: ${SORT_LABEL_BY_VALUE[values.sort]}`, removeUpdates: { sort: null } });
  }
  return chips;
}

function getSearchPlaceholder(action: string, brand?: string): string {
  if (brand) return `搜索 ${brand} 商品、店铺或详情关键词`;
  if (action.startsWith("/brands/")) return "搜索此品牌商品、店铺或详情关键词";
  if (action === "/products") return "搜索商品、店铺或详情关键词（如 真机cdk）";
  return "搜索当前商品报价、店铺或详情关键词";
}

export function OfferScopeControls({
  action,
  values,
  resetHref,
  hiddenFields = {},
  defaultOpen = false,
  compact = false,
  quickFilter,
  showDeliveryShortcuts = true,
  toolbarHeader,
  explicitComparable = false,
  scopeExpanded = false,
}: {
  action: string;
  values: OfferFilterValues;
  resetHref: string;
  hiddenFields?: Record<string, string>;
  defaultOpen?: boolean;
  compact?: boolean;
  quickFilter?: React.ReactNode;
  showDeliveryShortcuts?: boolean;
  toolbarHeader?: React.ReactNode;
  /** True when the visitor explicitly locked `comparable=true` in the URL. */
  explicitComparable?: boolean;
  /** True when the page auto-widened a zero-result comparable scope to related offers. */
  scopeExpanded?: boolean;
}) {
  const activeFilterCount = Object.entries(values).filter(([name, value]) => {
    if (!value) return false;
    if (name === "comparable") return value === "false";
    if (name === "sort") return false;
    return true;
  }).length;
  const searchTerm = hiddenFields.q || "";
  const searchFilters: Record<string, string> = {};
  for (const [k, v] of Object.entries({ ...hiddenFields, ...values })) {
    if (v) searchFilters[k] = v;
  }
  // Preserve explicit comparable=true (e.g. after clicking "只看可比") while
  // omitting implicit default comparable=true so search submission, delivery
  // switches, quick pills, chips, and sort never accidentally lock out
  // zero-result search auto-widening.
  const urlFilters: Record<string, string> = { ...searchFilters };
  if (urlFilters.comparable === "true" && !explicitComparable) {
    delete urlFilters.comparable;
  }
  // When searching or after auto-widen, disabling "含相关商品" must emit an
  // explicit comparable=true so the page does not immediately auto-widen again.
  const closeComparableValue: string | null = (Boolean(searchTerm) || scopeExpanded) ? "true" : null;

  const searchPlaceholder = getSearchPlaceholder(action, hiddenFields.brand);
  const deliveryHref = (deliveryType: string) =>
    buildFilterHref(action, urlFilters, { delivery_type: deliveryType || null });
  const toggleHref = (updates: Record<string, string | null>) => buildFilterHref(action, urlFilters, updates);
  const activeChips = buildActiveChips(values, closeComparableValue);
  const scopeKey = JSON.stringify({ action, values, hiddenFields, explicitComparable, scopeExpanded });

  const deliverySwitch = showDeliveryShortcuts && (
    <SlidingGroup as="nav" className="offer-delivery-switch" ariaLabel="交付方式快捷切换" activeKey={values.delivery_type || "all"}>
      {QUICK_DELIVERY_OPTIONS.map(([value, label]) => (
        <Link key={value || "all"} prefetch={false} rel="nofollow" href={deliveryHref(value)} scroll={false} aria-current={values.delivery_type === value ? "page" : undefined}>
          {label}
        </Link>
      ))}
    </SlidingGroup>
  );

  const quickPills: { key: string; label: string; active: boolean; updates: Record<string, string | null> }[] = [
    { key: "in_stock", label: "仅看有货", active: values.in_stock === "true", updates: { in_stock: values.in_stock === "true" ? null : "true" } },
    { key: "auto_delivery", label: "自动发货", active: values.auto_delivery === "true", updates: { auto_delivery: values.auto_delivery === "true" ? null : "true" } },
    { key: "warranty", label: "有质保", active: values.warranty === "covered", updates: { warranty: values.warranty === "covered" ? null : "covered" } },
    ...(showDeliveryShortcuts ? [
      { key: "card_code", label: "卡密 / CDK", active: values.delivery_type === "card_code", updates: { delivery_type: values.delivery_type === "card_code" ? null : "card_code" } },
      { key: "one_month", label: "月付", active: values.period === "one_month", updates: { period: values.period === "one_month" ? null : "one_month" } },
    ] : []),
    { key: "related", label: "含相关商品", active: values.comparable === "false", updates: { comparable: values.comparable === "false" ? closeComparableValue : "false" } },
  ];

  return (
    <section className={`offer-search-toolbar ${compact ? "catalog-filters" : "offer-filters py-5"}${toolbarHeader ? " directory-filters" : ""}`} aria-label="报价筛选">
      <FilterDisclosureBehavior scopeKey={scopeKey} />
      {toolbarHeader}
      {deliverySwitch}
      <details className="offer-filter-disclosure" open={defaultOpen}>
        <summary><SlidersHorizontal size={17} aria-hidden="true" />筛选 {activeFilterCount ? <span>{activeFilterCount}</span> : null}<CaretDown size={14} className="filter-disclosure-chevron" aria-hidden="true" /></summary>
        <div className="mt-3"><FilterForm key={scopeKey} action={action} values={values} hiddenFields={hiddenFields} /></div>
      </details>
      <div className="offer-toolbar-search">
        <SearchBox key={JSON.stringify({ action, urlFilters })} action={action} defaultValue={searchTerm} filters={urlFilters} placeholder={searchPlaceholder} mobilePlaceholder="搜索标题、店铺或关键词" compact />
      </div>
      {quickFilter ? (
        <div className="filter-toolbar-actions">
          {quickFilter}
        </div>
      ) : null}
      <div className="offer-quick-bar">
        <CatalogScrollNav as="div" role="group" label="快捷筛选" className="offer-quick-pills" activeKey={quickPills.filter((p) => p.active).map((p) => p.key).join(",") || "none"} autoScrollActive={false}>
          {quickPills.map((pill) => (
            <Link
              key={pill.key}
              prefetch={false}
              rel="nofollow"
              scroll={false}
              href={toggleHref(pill.updates)}
              className="offer-quick-pill"
              data-active={pill.active ? "true" : undefined}
            >
              {pill.active ? <Check size={12} weight="bold" aria-hidden="true" /> : null}
              {pill.label}
              {pill.active ? <span className="sr-only">（已选）</span> : null}
            </Link>
          ))}
        </CatalogScrollNav>
        <OfferSortControl
          action={action}
          currentFilters={urlFilters}
          value={values.sort || ""}
          hasSearch={Boolean(searchTerm)}
        />
      </div>
      {activeChips.length > 0 ? (
        <div className="offer-active-chips" aria-label="当前已选筛选">
          {activeChips.map((chip) => (
            <Link
              key={chip.key}
              prefetch={false}
              rel="nofollow"
              scroll={false}
              href={toggleHref(chip.removeUpdates)}
              className="offer-active-chip"
              aria-label={`移除筛选：${chip.label}`}
            >
              <span>{chip.label}</span>
              <X size={12} aria-hidden="true" />
            </Link>
          ))}
          <Link prefetch={false} rel="nofollow" scroll={false} href={resetHref} className="offer-chips-clear">
            重置全部
          </Link>
        </div>
      ) : null}
    </section>
  );
}
