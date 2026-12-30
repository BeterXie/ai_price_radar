"use client";

import { useCallback, useEffect, useId, useRef, useState, type CSSProperties } from "react";
import { ArrowUpRight, Pause, Play, Sparkle } from "@phosphor-icons/react";
import { LiquidGlassLayers } from "@/components/motion/liquid-glass";
import { BANNER_KINDS, DEFAULT_BANNER_MOTION, MAX_HOME_BANNERS } from "@/lib/home-banner";
import type { HomeBannerList, HomeBannerMotion, HomeBannerPublic } from "@/lib/types";

type Preview = "static" | "playback";

function isArticleSlide(item: HomeBannerPublic) {
  return !item.image_only && !item.video_url && item.content_type !== "sponsor"
    && (item.content_type === "news" || item.link_url.startsWith("/skills/"));
}

export function HomeBanner({ data, preview, mobilePreview = false }: { data: HomeBannerList; preview?: Preview; mobilePreview?: boolean }) {
  if (!data.enabled || !data.items.length) return null;
  const motion = data.motion ?? DEFAULT_BANNER_MOTION;
  return <BannerCarousel key={JSON.stringify([data.items.map(item => item.id), motion, preview, mobilePreview])}
    items={data.items.slice(0, MAX_HOME_BANNERS)} autoplay={data.autoplay} motion={motion} preview={preview} mobilePreview={mobilePreview} />;
}

function BannerCarousel({ items, autoplay, motion, preview, mobilePreview }: {
  items: HomeBannerPublic[]; autoplay: boolean; motion: HomeBannerMotion; preview?: Preview; mobilePreview: boolean;
}) {
  const [index, setIndex] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [hovered, setHovered] = useState(false);
  const [visible, setVisible] = useState(false);
  const [pageVisible, setPageVisible] = useState(true);
  const [reducedMotion, setReducedMotion] = useState(true);
  const [announcement, setAnnouncement] = useState("");
  const [intro, setIntro] = useState<"expanded" | "settling" | "settled">(
    motion.shrink_enabled && preview !== "static" ? "expanded" : "settled"
  );
  const rootRef = useRef<HTMLElement>(null);
  const touchRef = useRef<{ x: number; y: number } | null>(null);
  const swipeUntil = useRef(0);
  const instanceId = useId();
  const current = items[index];
  const hasMedia = items.some(item => item.image_only || Boolean(item.video_url));

  useEffect(() => {
    const query = window.matchMedia("(prefers-reduced-motion: reduce)");
    setReducedMotion(query.matches);
    setPlaying(autoplay && preview !== "static" && !query.matches);
    const preference = () => { setReducedMotion(query.matches); if (query.matches) setPlaying(false); };
    const visibility = () => setPageVisible(!document.hidden);
    visibility();
    query.addEventListener("change", preference);
    document.addEventListener("visibilitychange", visibility);
    const observer = new IntersectionObserver(([entry]) => setVisible(entry.isIntersecting && entry.intersectionRatio >= .25), { threshold: .25 });
    if (rootRef.current) observer.observe(rootRef.current);
    const stage = rootRef.current?.querySelector(".home-banner-stage");
    const settle = (event: Event) => {
      if (event.target === stage && (event as AnimationEvent).animationName === "banner-settle") setIntro("settled");
    };
    stage?.addEventListener("animationend", settle);
    stage?.addEventListener("animationcancel", settle);
    return () => {
      query.removeEventListener("change", preference);
      document.removeEventListener("visibilitychange", visibility);
      observer.disconnect();
      stage?.removeEventListener("animationend", settle);
      stage?.removeEventListener("animationcancel", settle);
    };
  }, [autoplay, preview]);

  useEffect(() => {
    if (!hasMedia || !motion.shrink_enabled || preview === "static" || window.matchMedia("(prefers-reduced-motion: reduce)").matches || (rootRef.current?.getBoundingClientRect().width ?? 0) < 601) {
      setIntro("settled");
      return;
    }
    if (intro !== "expanded" || !visible || !pageVisible) return;
    const timer = window.setTimeout(() => {
      setIntro((rootRef.current?.getBoundingClientRect().width ?? 0) < 601 ? "settled" : "settling");
    }, motion.shrink_delay_ms);
    return () => window.clearTimeout(timer);
  }, [hasMedia, intro, visible, pageVisible, preview, reducedMotion, motion.shrink_enabled, motion.shrink_delay_ms]);

  useEffect(() => {
    if (intro !== "settled" || !playing || reducedMotion || hovered || !visible || !pageVisible || items.length < 2) return;
    const timer = window.setTimeout(() => setIndex(value => (value + 1) % items.length), motion.interval_ms);
    return () => window.clearTimeout(timer);
  }, [index, intro, playing, reducedMotion, hovered, visible, pageVisible, items.length, motion.interval_ms]);

  const choose = (next: number) => {
    const selected = (next + items.length) % items.length;
    // A manual switch during the initial hold leaves the next slide at its
    // normal height. Never run the first slide's delayed animation on it.
    if (selected !== index && intro === "expanded") setIntro("settled");
    setPlaying(false);
    setIndex(selected);
    setAnnouncement(`第 ${selected + 1} 张，共 ${items.length} 张：${items[selected].title}`);
  };

  return (
    <section ref={rootRef} className="home-banner" aria-label="首页精选" aria-roledescription="轮播" data-theme={current.theme}
      data-has-media={hasMedia} data-media={current.image_only || Boolean(current.video_url)} data-intro={intro}
      data-article={isArticleSlide(current)}
      data-height={motion.shrink_enabled ? motion.settled_height : "full"}
      style={{ "--banner-fade": `${motion.transition_ms}ms`, "--banner-shrink-time": `${motion.shrink_duration_ms}ms` } as CSSProperties}
      onMouseEnter={() => setHovered(!preview)} onMouseLeave={() => setHovered(false)}
      onFocusCapture={() => setPlaying(false)}
      onKeyDown={event => {
        if (!(event.target as HTMLElement).closest(".home-banner-dots")) return;
        if (event.key === "ArrowLeft" || event.key === "ArrowRight") { event.preventDefault(); choose(index + (event.key === "ArrowRight" ? 1 : -1)); }
      }}
      onClickCapture={event => { if (Date.now() < swipeUntil.current) { event.preventDefault(); event.stopPropagation(); } }}
      onPointerDown={event => { if (event.pointerType === "touch" && !(event.target as HTMLElement).closest("button")) touchRef.current = { x: event.clientX, y: event.clientY }; }}
      onPointerCancel={() => { touchRef.current = null; }}
      onPointerUp={event => {
        const start = touchRef.current;
        touchRef.current = null;
        if (!start) return;
        const dx = event.clientX - start.x, dy = event.clientY - start.y;
        if (Math.abs(dx) > 55 && Math.abs(dx) > Math.abs(dy) * 1.6) {
          swipeUntil.current = Date.now() + 500;
          choose(index + (dx < 0 ? 1 : -1));
        }
      }}>
      <div className="home-banner-stage" aria-live="off">
        {items.map((item, position) => (
          <article className="home-banner-slide" key={item.id} data-active={position === index} data-theme={item.theme}
            data-article={isArticleSlide(item)}
            data-media={item.image_only || Boolean(item.video_url)} data-video={!item.image_only && Boolean(item.video_url)}
            id={`${instanceId}-${item.id}`} role="group" aria-roledescription="幻灯片" aria-label={`${position + 1} / ${items.length}`}
            aria-hidden={position !== index} inert={position !== index}>
            <BannerContent item={item} preview={Boolean(preview)} mobilePreview={mobilePreview} priority={position === 0 && !preview}
              active={position === index && visible && pageVisible} reducedMotion={reducedMotion} onMediaInteraction={() => setPlaying(false)} />
          </article>
        ))}
      </div>
      {items.length > 1 && (
        <div className="home-banner-footer">
          <div className="home-banner-dots" role="group" aria-label="选择精选内容">
            {items.map((item, position) => <button key={item.id} type="button" onClick={() => choose(position)}
              aria-pressed={position === index} aria-controls={`${instanceId}-${item.id}`} aria-label={`查看第 ${position + 1} 张：${item.title}`}>
              <span aria-hidden="true" />
            </button>)}
          </div>
        </div>
      )}
      <span className="sr-only" role="status">{announcement}</span>
    </section>
  );
}

function BannerContent({ item, priority, preview, mobilePreview, active, reducedMotion, onMediaInteraction }: {
  item: HomeBannerPublic; priority: boolean; preview: boolean; mobilePreview: boolean;
  active: boolean; reducedMotion: boolean; onMediaInteraction: () => void;
}) {
  const [failedImages, setFailedImages] = useState<string[]>([]);
  const [loadedImage, setLoadedImage] = useState("");
  const imageRef = useRef<HTMLImageElement>(null);
  const [failedLogo, setFailedLogo] = useState("");
  const [videoPlaying, setVideoPlaying] = useState(false);
  const mobileImage = failedImages.includes(item.mobile_image_url) ? "" : item.mobile_image_url;
  const desktopImage = failedImages.includes(item.image_url) ? "" : item.image_url;
  const imageKey = `${desktopImage}|${mobileImage}`;
  const hasImage = Boolean(desktopImage || mobileImage);
  const imageReady = hasImage && loadedImage === imageKey;
  const failImage = useCallback((image: HTMLImageElement) => {
    const failed = mobileImage && image.currentSrc === new URL(mobileImage, document.baseURI).href
      ? mobileImage : desktopImage || mobileImage;
    setFailedImages(current => current.includes(failed) ? current : [...current, failed]);
  }, [desktopImage, mobileImage]);
  useEffect(() => {
    // Cached images may finish before hydration attaches the load handler.
    const image = imageRef.current;
    if (image?.complete) {
      if (image.naturalWidth > 0) setLoadedImage(imageKey);
      else failImage(image);
    }
  }, [imageKey, failImage]);
  const showVideo = Boolean(item.video_url) && !item.image_only;
  const kind = BANNER_KINDS[item.content_type];
  // Resolve absolute same-origin links after hydration too; linked articles use paths.
  const [origin, setOrigin] = useState("");
  useEffect(() => setOrigin(window.location.origin), []);
  let external = !item.link_url.startsWith("/");
  if (external && origin) {
    try { external = new URL(item.link_url, origin).origin !== origin; } catch { /* Incomplete editor URL. */ }
  }
  const newTab = external || item.navigation_mode === "new_tab";
  const click = () => {
    void fetch(`/api/v1/home-banners/${item.id}/click`, { method: "POST", keepalive: true }).catch(() => {});
  };
  return (
    <>
      {!preview && <a className="home-banner-link" href={item.link_url} data-banner-navigation={item.navigation_mode}
        aria-label={`${item.title}${item.image_only ? "" : ` · ${item.cta_text}`}${newTab ? "（新窗口）" : ""}`} onClick={click} onAuxClick={event => { if (event.button === 1) click(); }}
        {...(newTab ? { target: "_blank", rel: item.content_type === "sponsor" ? "noopener noreferrer sponsored nofollow" : "noopener noreferrer" } : item.content_type === "sponsor" ? { rel: "sponsored nofollow" } : {})} />}
      {(!item.image_only || !imageReady) && <div className="home-banner-copy" data-video-playing={videoPlaying}>
        <p className="home-banner-meta"><span className="home-banner-badge">{kind.badge}</span><span>{item.sponsor_name || "AI Price Memory"}</span>
          {item.content_type === "news" && item.published_at && <time dateTime={item.published_at}>{new Date(item.published_at).toLocaleDateString("zh-CN", { timeZone: "Asia/Shanghai", month: "2-digit", day: "2-digit" })}</time>}
        </p>
        <h2>{item.title}</h2>
        {item.description && <p className="home-banner-description">{item.description}</p>}
        <span className="home-banner-cta">{item.cta_text}<ArrowUpRight size={18} aria-hidden="true" /></span>
      </div>}
      <div className="home-banner-media" data-mobile={isArticleSlide(item) || item.image_only || Boolean(mobileImage || item.video_url)} data-video={showVideo} aria-busy={hasImage && !imageReady}>
        {hasImage ? <picture key={imageKey} className="home-banner-picture">
          {mobileImage && <source media={mobilePreview ? "(min-width: 0px)" : "(max-width: 600px)"} srcSet={mobileImage} />}
          {/* Admin image hosts vary; the API validates public HTTPS URLs. */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img ref={imageRef} src={desktopImage || mobileImage} alt={item.image_alt} width={600} height={400}
            loading="eager" fetchPriority={priority ? "high" : "low"} decoding="async"
            onLoad={() => setLoadedImage(imageKey)} onError={event => failImage(event.currentTarget)} />
        </picture> : <div className="home-banner-art" aria-hidden="true">
          <span className="home-banner-orbit" /><span className="home-banner-spark"><Sparkle size={27} weight="fill" /></span>
          <div className="home-banner-art-card"><span>PRICE MEMORY <ArrowUpRight size={14} /></span><strong>{kind.art}</strong><i /><i /><i /></div>
        </div>}
        {showVideo && <BannerVideo key={item.video_url} item={item} active={active} reducedMotion={reducedMotion} preview={preview} onInteraction={onMediaInteraction} onPlaybackChange={setVideoPlaying} />}
      </div>
      {(showVideo || item.image_only) && item.logo_url && failedLogo !== item.logo_url && (
        // Keep the original brand asset crisp and outside the poster's crop.
        // eslint-disable-next-line @next/next/no-img-element
        <img className="home-banner-logo" src={item.logo_url} alt={`${item.sponsor_name || item.title} Logo`}
          width={64} height={64} loading={priority ? "eager" : "lazy"} onError={() => setFailedLogo(item.logo_url)} />
      )}
      {(showVideo || item.image_only) && item.content_type === "sponsor" && <span className="home-banner-video-sponsor">赞助 · 广告</span>}
    </>
  );
}

function BannerVideo({ item, active, reducedMotion, preview, onInteraction, onPlaybackChange }: {
  item: HomeBannerPublic; active: boolean; reducedMotion: boolean; preview: boolean; onInteraction: () => void;
  onPlaybackChange: (playing: boolean) => void;
}) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [mounted, setMounted] = useState(false);
  const [intent, setIntent] = useState<"play" | "pause" | null>(null);
  const [playing, setPlaying] = useState(false);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const shouldPlay = active && !failed && intent !== "pause" && (intent === "play" || (item.video_autoplay && !reducedMotion && !preview));

  useEffect(() => { onPlaybackChange(playing); }, [playing, onPlaybackChange]);
  useEffect(() => { if (shouldPlay) setMounted(true); }, [shouldPlay]);
  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    if (!shouldPlay) { video.pause(); return; }
    let cancelled = false;
    video.muted = true;
    void video.play().catch(error => {
      if (!cancelled && error?.name !== "AbortError") setPlaying(false);
    });
    return () => { cancelled = true; video.pause(); };
  }, [shouldPlay, mounted]);

  return <>
    {mounted && !failed && <video ref={videoRef} className="home-banner-video" data-ready={ready} src={item.video_url}
      poster={item.image_url || item.mobile_image_url || undefined} muted playsInline loop={!reducedMotion} preload="none"
      aria-hidden="true" tabIndex={-1} disablePictureInPicture
      onPlaying={() => { setPlaying(true); setReady(true); }} onPause={() => setPlaying(false)}
      onEnded={() => { setPlaying(false); if (reducedMotion) setIntent("pause"); }} onError={() => { setFailed(true); setPlaying(false); }} />}
    {!failed && <button type="button" className="home-banner-video-control icon-bloom" aria-label={playing ? "暂停视频预览" : "播放视频预览"}
      aria-pressed={playing} onClick={() => {
        setIntent(playing ? "pause" : "play");
        if (!playing && videoRef.current) void videoRef.current.play().catch(() => {});
        onInteraction();
      }}>
      <LiquidGlassLayers variant="clear" />
      <span className="lg-content">{playing ? <Pause size={18} weight="fill" /> : <Play size={18} weight="fill" />}</span>
    </button>}
  </>;
}
