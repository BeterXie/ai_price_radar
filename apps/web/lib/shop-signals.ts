import { WARRANTY_LABELS } from "./catalog";
import type { ShopTrustSignals } from "./types";

export const SHOP_SIGNALS_METHOD_HREF = "/methodology#shop-signals";

const MISSING = "数据不足";

export function formatSignalDays(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return MISSING;
  if (value < 1) return "不足 1 天";
  return `${value >= 10 ? Math.round(value) : Math.round(value * 10) / 10} 天`;
}

export function formatSignalShare(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return MISSING;
  const percent = value * 100;
  if (percent > 0 && percent < 1) return "<1%";
  return `${Math.round(percent)}%`;
}

export function formatSignalCount(value: number | null | undefined, unit: string): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return MISSING;
  return `${value} ${unit}`;
}

function sample(size: number, unit = "条报价"): string {
  return `样本 ${size} ${unit}`;
}

export type ShopSignalItem = {
  key: string;
  label: string;
  value: string;
  detail: string;
};

export function shopSignalItems(signals: ShopTrustSignals): ShopSignalItem[] {
  const { offer_lifetime: lifetime, churn, price_changes: changes, low_price: lowPrice, auto_delivery: auto, corrections } = signals;
  const warranties = signals.warranty_mix
    .slice(0, 3)
    .map((item) => `${WARRANTY_LABELS[item.warranty] || item.warranty} ${item.count}`)
    .join(" · ");
  return [
    {
      key: "listed",
      label: "已收录",
      value: formatSignalCount(signals.listed_days, "天"),
      detail: "首次收录至今",
    },
    {
      key: "lifetime",
      label: "报价存活中位数",
      value: formatSignalDays(lifetime.median_days),
      detail: `近 ${lifetime.window_days} 天出现过的报价 · ${sample(lifetime.sample_size)}`,
    },
    {
      key: "churn",
      label: `近 ${churn.window_days} 天上新 / 下架`,
      value: churn.new_count === null || churn.gone_count === null ? MISSING : `${churn.new_count} / ${churn.gone_count}`,
      detail: sample(churn.sample_size),
    },
    {
      key: "price-changes",
      label: `近 ${changes.window_days} 天调价`,
      value: formatSignalCount(changes.change_count, "次"),
      detail: changes.per_offer === null
        ? "不含库存变化"
        : `每条当前报价 ${changes.per_offer} 次 · 不含库存变化`,
    },
    {
      key: "low-price",
      label: "异常低价占比",
      value: formatSignalShare(lowPrice.share),
      detail: lowPrice.sample_size
        ? `${lowPrice.flagged_count} / ${lowPrice.sample_size} 条可比较有货报价`
        : "暂无可比较有货报价",
    },
    {
      key: "auto-delivery",
      label: "自动发货",
      value: formatSignalShare(auto.share),
      detail: auto.unknown_count
        ? `未注明 ${auto.unknown_count} · ${sample(auto.sample_size)}`
        : sample(auto.sample_size),
    },
    {
      key: "warranty",
      label: "质保分布",
      value: signals.warranty_mix.length ? WARRANTY_LABELS[signals.warranty_mix[0].warranty] || signals.warranty_mix[0].warranty : MISSING,
      detail: warranties ? `${warranties} · ${sample(signals.warranty_sample_size)}` : sample(signals.warranty_sample_size),
    },
    {
      key: "corrections",
      label: "纠错记录",
      value: formatSignalCount(corrections.total, "条"),
      detail: `已处理 ${corrections.resolved} · 商家回应 ${corrections.merchant_responded}`,
    },
  ];
}

/** Two or three short facts for one-line shop context on an offer page. */
export function shopSignalSummary(signals: ShopTrustSignals | null | undefined): string[] {
  if (!signals) return [];
  const parts: string[] = [];
  if (signals.listed_days !== null) parts.push(`已收录 ${signals.listed_days} 天`);
  if (signals.offer_lifetime.median_days !== null) {
    parts.push(`报价存活中位 ${formatSignalDays(signals.offer_lifetime.median_days)}`);
  }
  const { total, resolved } = signals.corrections;
  parts.push(total ? `纠错 ${total} 条（已处理 ${resolved}）` : "暂无纠错记录");
  return parts;
}
