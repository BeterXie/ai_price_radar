import { promoApiPath } from "./brands";
import type { RelayHistory, RelayHistoryDay, RelayIncident } from "./types";

const publicApiBase = process.env.NEXT_PUBLIC_API_BASE_URL || "";

export const RELAY_STATUS_LABELS: Record<string, string> = {
  healthy: "请求正常", unhealthy: "接口异常", timeout: "请求超时",
  connection_error: "连接失败", credential_error: "密钥或权限异常",
  config_error: "检测配置异常", rate_limited: "接口限流", invalid_response: "返回内容无效",
  stale: "检测数据已过期", not_checked: "尚未检测", disabled: "未开启监测",
};

export type DayTone = "empty" | "diagnostic" | "good" | "degraded" | "bad";

export function dayTone(day?: RelayHistoryDay | null): DayTone {
  if (!day || day.availability === null || day.sample_count === 0) return day && day.diagnostic_count > 0 ? "diagnostic" : "empty";
  if (day.availability >= 99) return "good";
  if (day.availability >= 90) return "degraded";
  return "bad";
}

export function shortDate(date: string) {
  const [, month, day] = date.split("-").map(Number);
  return month && day ? `${month}月${day}日` : date;
}

export function dayLabel(day: RelayHistoryDay) {
  const parts = [shortDate(day.date)];
  if (day.sample_count === 0) {
    parts.push(day.diagnostic_count > 0 ? `仅配置诊断 ${day.diagnostic_count} 次` : "无检测");
    return parts.join(" · ");
  }
  parts.push(`可用率 ${day.availability}%（${day.success_count}/${day.sample_count}）`);
  const candy = day.candy_passed_count + day.candy_failed_count;
  parts.push(candy ? `糖果 ${day.candy_passed_count}/${candy} 通过` : "糖果无有效判定");
  return parts.join(" · ");
}

export function historyAvailability(daily: RelayHistoryDay[]) {
  const samples = daily.reduce((sum, day) => sum + day.sample_count, 0);
  const successes = daily.reduce((sum, day) => sum + day.success_count, 0);
  return samples ? Math.round((successes / samples) * 10000) / 100 : null;
}

export function shortTime(value: string) {
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return "";
  const parts = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false,
  }).formatToParts(date);
  const get = (type: Intl.DateTimeFormatPartTypes) => parts.find((part) => part.type === type)?.value || "";
  return `${get("month")}-${get("day")} ${get("hour")}:${get("minute")}`;
}

export function durationLabel(start: string, end: string) {
  const minutes = Math.max(0, Math.round((Date.parse(end) - Date.parse(start)) / 60000));
  if (!Number.isFinite(minutes)) return "";
  if (minutes < 60) return `${Math.max(1, minutes)} 分钟`;
  const hours = Math.round(minutes / 60);
  return hours < 48 ? `${hours} 小时` : `${Math.round(hours / 24)} 天`;
}

export function incidentTitle(incident: RelayIncident) {
  return incident.kind === "outage" ? "服务中断" : "糖果题连续答错";
}

export function incidentDetail(incident: RelayIncident) {
  if (incident.kind !== "outage") return `连续 ${incident.probe_count} 次`;
  const parts = [`连续 ${incident.probe_count} 次失败`];
  if (incident.status) parts.push(RELAY_STATUS_LABELS[incident.status] || "异常");
  if (incident.http_status_class) parts.push(`HTTP ${incident.http_status_class}`);
  return parts.join(" · ");
}

export function incidentPeriod(incident: RelayIncident) {
  const start = shortTime(incident.started_at);
  if (incident.ongoing || !incident.ended_at) return `${start} 起 · 持续中`;
  return `${start} 起 · 约 ${durationLabel(incident.started_at, incident.ended_at)}后恢复`;
}

export async function fetchRelayHistory(stationId: number, signal?: AbortSignal): Promise<RelayHistory | null> {
  const response = await fetch(`${publicApiBase}${promoApiPath(`/relays/${stationId}/history`)}`, { signal });
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(`API ${response.status}`);
  return (await response.json()) as RelayHistory;
}
