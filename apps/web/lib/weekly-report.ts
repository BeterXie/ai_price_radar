export const REPORT_TITLE = "AI 订阅价格周报";
export const REPORTS_PATH = "/reports";
export const ARTICLES_REPORT_PREVIEW_LIMIT = 3;
export const MIN_REPORT_YEAR = 2000;
export const MAX_REPORT_YEAR = 2100;

export function reportPath(week: string): string {
  return `${REPORTS_PATH}/${encodeURIComponent(week)}`;
}

const WEEK_RE = /^(\d{4})-W(\d{2})$/;
const DAY_MS = 86_400_000;

/** ISO 8601 week count (52 or 53) of an ISO week-numbering year. */
export function isoWeeksInYear(year: number): number {
  // December 28 always falls in the last ISO week of its year.
  const date = new Date(0);
  date.setUTCFullYear(year, 11, 28);
  const weekday = date.getUTCDay() || 7;
  date.setUTCDate(date.getUTCDate() + 4 - weekday);
  const yearStart = new Date(0);
  yearStart.setUTCFullYear(date.getUTCFullYear(), 0, 1);
  return Math.ceil(((date.getTime() - yearStart.getTime()) / DAY_MS + 1) / 7);
}

/** Parse a `YYYY-Www` report id; returns null for malformed or out-of-range ISO weeks. */
export function parseReportWeek(value: string | null | undefined): { year: number; week: number } | null {
  const match = WEEK_RE.exec(value || "");
  if (!match) return null;
  const year = Number(match[1]);
  const week = Number(match[2]);
  if (year < MIN_REPORT_YEAR || year > MAX_REPORT_YEAR || week < 1 || week > isoWeeksInYear(year)) return null;
  return { year, week };
}

export function reportWeekLabel(year: number, week: number): string {
  return `${year} 第${week}周`;
}

export function reportTitle(year: number, week: number): string {
  return `${REPORT_TITLE} ${reportWeekLabel(year, week)}`;
}

const shanghaiParts = new Intl.DateTimeFormat("en-US", {
  timeZone: "Asia/Shanghai",
  year: "numeric",
  month: "numeric",
  day: "numeric",
});

function cstParts(date: Date): { year: string; month: string; day: string } {
  const map: Record<string, string> = {};
  for (const part of shanghaiParts.formatToParts(date)) {
    if (part.type === "year" || part.type === "month" || part.type === "day") {
      map[part.type] = part.value;
    }
  }
  return { year: map.year || "", month: map.month || "", day: map.day || "" };
}

/** Inclusive Beijing-time date range of a report week whose end is exclusive. */
export function reportDateRange(startsAt: string, endsAt: string): string {
  const start = new Date(startsAt);
  const end = new Date(new Date(endsAt).getTime() - 1);
  if (!Number.isFinite(start.getTime()) || !Number.isFinite(end.getTime())) return "";
  const s = cstParts(start);
  const e = cstParts(end);
  const startText = `${s.month}月${s.day}日`;
  const endText = `${e.month}月${e.day}日`;
  return s.year === e.year
    ? `${startText} – ${endText}`
    : `${s.year}年${startText} – ${e.year}年${endText}`;
}

export function formatChangePercent(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  if (value === 0) return "0%";
  return `${value > 0 ? "+" : "−"}${Math.abs(value).toFixed(1)}%`;
}

export function changeTone(value: number | null | undefined): "down" | "up" | "flat" | "none" {
  if (value === null || value === undefined || !Number.isFinite(value)) return "none";
  if (value < 0) return "down";
  if (value > 0) return "up";
  return "flat";
}

export function formatRate(value: number | null | undefined): string {
  return value === null || value === undefined || !Number.isFinite(value) ? "—" : `${Number(value.toFixed(1))}%`;
}
