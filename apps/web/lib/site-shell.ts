import { cache } from "react";
import { apiFetch } from "./api";
import type { Meta } from "./types";
import type { SiteSettings } from "./site-content";
import { IS_PRIMARY_SITE, siteApiPath } from "./brands";

// Public site chrome is identical for every visitor. Its one-minute cache
// lets article routes prerender without baking a visitor's cookie into HTML.
const options = { next: { revalidate: 60, tags: ["site-shell"] } };
export const getShellMeta = cache(async () => {
  const meta = await apiFetch<Meta>("/api/v1/meta", 1, options);
  if (IS_PRIMARY_SITE) return meta;
  const settings = await getShellSettings();
  return { ...meta, advertise_enabled: settings.advertise_enabled, relay_hub_enabled: settings.relay_hub_enabled,
    site_notice: { enabled: Boolean(settings.notice_title), badge: "公告", title: settings.notice_title, content: settings.notice_content, link_text: settings.notice_link ? "查看详情" : "", link_url: settings.notice_link },
    community_notice: { title: "", desc: "", qq_group: "", btn_text: "", ...meta.community_notice, enabled: false },
  };
});
export const getShellSettings = cache(() => apiFetch<SiteSettings>(siteApiPath("/settings"), 1, options));
