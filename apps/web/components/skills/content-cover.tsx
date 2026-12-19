"use client";

import { useEffect, useRef, useState } from "react";
import { BRANDS } from "@/lib/brands";
import { safeExternalHttpsUrl } from "@/lib/safe-url";
import type { CommunitySkillSummary } from "@/lib/types";

const SHARED_ARTICLE_MEDIA_ORIGIN = BRANDS.pricememo.url;

function coverTopic(kind: string, slug: string) {
  if (kind === "pk") return "comparison";
  if (kind === "benchmark") return "benchmark";
  if (slug.includes("muse")) return "muse";
  if (/(?:guide|tutorial|codex)/.test(slug)) return "guide";
  return "news";
}

export function coverSource(skill: Pick<CommunitySkillSummary, "cover_url" | "kind" | "slug">) {
  const url = skill.cover_url || "";
  const source = /^\/article-media\/[\w-]+\.(?:webp|png|jpe?g|avif)$/i.test(url) ? url : safeExternalHttpsUrl(url);
  return { source, fallback: "/covers/" + coverTopic(skill.kind, skill.slug) + ".svg" };
}

export function renderCoverSource(source: string | null, fallback: string, failedSource: string | null, remoteFailedSource: string | null) {
  if (!source || failedSource !== source) return source || fallback;
  const publicAsset = /^\/article-media\/[\w-]+\.(?:webp|png|jpe?g|avif)$/i.test(source);
  if (publicAsset && remoteFailedSource !== source) return SHARED_ARTICLE_MEDIA_ORIGIN + source;
  return fallback;
}

export function ContentCover({ skill }: { skill: CommunitySkillSummary }) {
  const { source, fallback } = coverSource(skill);
  const [failed, setFailed] = useState<string | null>(null);
  const [remoteMediaFailed, setRemoteMediaFailed] = useState<string | null>(null);
  const image = useRef<HTMLImageElement>(null);
  useEffect(() => {
    const element = image.current;
    setFailed(null);
    setRemoteMediaFailed(null);
    if (!source || !element) return;
    const expected = new URL(source, window.location.href).href;
    if (element.currentSrc === expected && element.complete && element.naturalWidth === 0) setFailed(source);
  }, [source]);
  const src = renderCoverSource(source, fallback, failed, remoteMediaFailed);
  const handleError = () => {
    if (source && failed !== source) setFailed(source);
    else setRemoteMediaFailed(source);
  };
  return <div className="news-cover" aria-hidden="true">
    <img src={src} alt="" width={640} height={360}
      loading="lazy" decoding="async" referrerPolicy="no-referrer" ref={image} onError={handleError} />
  </div>;
}
