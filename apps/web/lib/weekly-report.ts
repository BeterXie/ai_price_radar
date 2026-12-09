export const REPORT_TITLE = "AI 订阅价格周报";

const WEEK_RE = /^(\d{4})-W(\d{2})$/;
const DAY_MS = 86_400_000;

/** ISO 8601 week count (52 or 53) of an ISO week-numbering year. */
export function isoWeeksInYear(year: number): number {
  // December 28 always falls in the last ISO week of its year.
  const date = new Date(Date.UTC(year, 11, 28));
  const weekday = date.getUTCDay() || 7;
  date.setUTCDate(date.getUTCDate() + 4 - weekday);
  const yearStart = Date.UTC(date.getUTCFullYear(), 0, 1);
  return Math.ceil(((date.getTime() - yearStart) / DAY_MS + 1) / 7);
}

/** Parse a `YYYY-Www` report id; returns null for malformed or nonexistent ISO weeks. */
export function parseReportWeek(value: string | null | undefined): { year: number; week: number } | null {
  const match = WEEK_RE.exec(value || "");
  if (!match) return null;
  const year = Number(match[1]);
  const week = Number(match[2]);
  if (year < 1 || week < 1 || week > isoWeeksInYear(year)) return null;
  return { year, week };
}

export function reportWeekLabel(year: number, week: number): string {
  return `${year} 第${week}周`;
}

export function reportTitle(year: number, week: number): string {
  return `${REPORT_TITLE} ${reportWeekLabel(year, week)}`;
}

const dayFormat = new Intl.DateTimeFormat("zh-CN", { timeZone: "Asia/Shanghai", month: "numeric", day: "numeric" });
const yearFormat = new Intl.DateTimeFormat("zh-CN", { timeZone: "Asia/Shanghai", year: "numeric" });

/** Inclusive Beijing-time date range of a report week whose end is exclusive. */
export function reportDateRange(startsAt: string, endsAt: string): string {
  const start = new Date(startsAt);
  const end = new Date(new Date(endsAt).getTime() - 1);
  if (!Number.isFinite(start.getTime()) || !Number.isFinite(end.getTime())) return "";
  const startText = dayFormat.format(start);
  const endText = dayFormat.format(end);
  const sameYear = yearFormat.format(start) === yearFormat.format(end);
  return sameYear ? `${startText} – ${endText}` : `${yearFormat.format(start)}${startText} – ${yearFormat.format(end)}${endText}`;
}

export function formatChangePercent(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  if (value === 0) return "0%";
  return `${value > 0 ? "+" : "−"}${Math.abs(value).toFixed(1)}%`;
}

export function changeTone(value: number | null | undefined): "down" | "up" | "flat" | "none" {
  if (value === null || value === undefined || !Number.isFinite(value)) return "none";
  return value < 0 ? "down" : value > 0 ? "up" : "flat";
}

export function formatRate(value: number | null | undefined): string {
  return value === null || value === undefined || !Number.isFinite(value) ? "—" : `${Number(value.toFixed(1))}%`;
}
