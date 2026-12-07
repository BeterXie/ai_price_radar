import type { CommunitySkillDetail } from "./types";
import { SITE_URL } from "./site";
import { safeExternalHttpsUrl, safeInternalPath } from "./safe-url";

export function skillImage(skill: CommunitySkillDetail): string {
  const match = /!\[[^\]]*\]\(([^\s)]+)(?:\s+[^)]*)?\)/.exec(skill.content_markdown);
  const image = match?.[1];
  const internal = safeInternalPath(image);
  if (internal) return new URL(internal, SITE_URL).href;
  return (image && safeExternalHttpsUrl(image)) || `${SITE_URL}/opengraph-image`;
}

export function skillJsonLd(skill: CommunitySkillDetail) {
  const url = `${SITE_URL}/skills/${encodeURIComponent(skill.slug)}`;
  return {
    "@context": "https://schema.org", "@type": "BlogPosting", "@id": `${url}#article`,
    headline: skill.title, description: skill.summary || skill.subtitle,
    url, mainEntityOfPage: { "@type": "WebPage", "@id": url }, inLanguage: "zh-CN",
    datePublished: skill.created_at, dateModified: skill.updated_at,
    image: [skillImage(skill)], keywords: skill.tags.join(", "),
    author: skill.author_name ? {
      "@type": "Person", name: skill.author_name,
      ...(safeExternalHttpsUrl(skill.author_url) ? { url: safeExternalHttpsUrl(skill.author_url) } : {}),
    } : { "@id": `${SITE_URL}/#organization` },
    publisher: { "@id": `${SITE_URL}/#organization` },
  };
}
