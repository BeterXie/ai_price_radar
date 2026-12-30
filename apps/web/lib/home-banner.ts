import type { HomeBannerAdmin, HomeBannerInput, HomeBannerKind, HomeBannerMotion, HomeBannerNavigation } from "./types";

export const MAX_HOME_BANNERS = 4;

export const DEFAULT_BANNER_MOTION: HomeBannerMotion = {
  interval_ms: 7000, transition_ms: 220, shrink_enabled: true,
  shrink_delay_ms: 5000, shrink_duration_ms: 2600, settled_height: "standard",
};

export const BANNER_NAVIGATION: Record<HomeBannerNavigation, string> = {
  radial: "中心扩散", expand: "卡片展开", fade: "淡入", direct: "直接跳转", new_tab: "新窗口",
};

export const BANNER_KINDS: Record<HomeBannerKind, { label: string; badge: string; art: string }> = {
  sponsor: { label: "赞助合作", badge: "赞助 · 广告", art: "API" },
  news: { label: "前沿资讯", badge: "前沿资讯", art: "AI /" },
  recommendation: { label: "站内推荐", badge: "站内推荐", art: "Explore" },
};

export function emptyBanner(): HomeBannerInput {
  return { content_type: "recommendation", theme: "jade", title: "", description: "", sponsor_name: "AI Price Memory",
    cta_text: "了解详情", link_url: "", image_url: "", mobile_image_url: "", logo_url: "", image_alt: "", content_id: null,
    video_url: "", video_autoplay: true, image_only: false, navigation_mode: "radial",
    published_at: null, starts_at: null, ends_at: null, is_enabled: false };
}

export function bannerDraft(item: HomeBannerAdmin): HomeBannerInput {
  const { id: _id, sort_order: _order, click_count: _clicks, content_available: _available, ...draft } = item;
  return draft;
}

export function bannerStatus(item: HomeBannerAdmin, enabled: boolean, adsEnabled: boolean, now = Date.now()): string {
  if (!item.is_enabled) return "草稿 / 已停用";
  if (!item.content_available) return "关联内容已撤下";
  if (item.ends_at && new Date(item.ends_at).getTime() <= now) return "已过期";
  if (item.starts_at && new Date(item.starts_at).getTime() > now) return "待上线";
  if (!enabled) return "待展示 · 总开关关闭";
  if (item.content_type === "sponsor" && !adsEnabled) return "待展示 · 广告已关闭";
  return "展示中";
}

export function localDateTime(value: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function utcDateTime(value: string): string | null {
  if (!value) return null;
  const date = new Date(value);
  return Number.isFinite(date.getTime()) ? date.toISOString() : null;
}
