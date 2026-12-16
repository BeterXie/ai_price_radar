export function money(value: string | number | null, currency = "CNY") {
  if (value === null || value === undefined || value === "") return "暂无有货价";
  const amount = Number(value);
  if (!Number.isFinite(amount)) return "暂无有货价";
  try {
    return new Intl.NumberFormat("zh-CN", {
      style: "currency",
      currency,
      currencyDisplay: "narrowSymbol",
      minimumFractionDigits: 2,
    }).format(amount);
  } catch {
    return "暂无有货价";
  }
}

// SQLite drops the zone suffix on the API's UTC datetime fields.
export function apiTimestamp(value: string) {
  return Date.parse(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?$/.test(value) ? value + "Z" : value);
}

export function exactTime(value: string | null) {
  if (!value) return "暂无";
  const date = new Date(apiTimestamp(value));
  if (!Number.isFinite(date.getTime())) return "暂无";
  const parts = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).formatToParts(date);
  const get = (type: Intl.DateTimeFormatPartTypes) => parts.find((part) => part.type === type)?.value || "";
  return `${get("year")}-${get("month")}-${get("day")} ${get("hour")}:${get("minute")} 北京时间`;
}

export function relativeTime(value: string | null, now = Date.now()) {
  if (!value) return "暂无更新";
  const diff = now - apiTimestamp(value);
  if (!Number.isFinite(diff)) return "暂无更新";
  const minutes = Math.max(0, Math.floor(diff / 60000));
  if (minutes < 1) return "刚刚";
  if (minutes < 60) return `${minutes} 分钟前`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} 小时前`;
  const days = Math.floor(hours / 24);
  return `${days} 天前`;
}

export function stockLabel(status: string) {
  return ({
    in_stock: "有货",
    unconfirmed: "待确认",
    out_of_stock: "缺货",
    unavailable: "不可用",
    unknown: "库存未知",
  } as Record<string, string>)[status] || status;
}
