"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { ArrowDown, ArrowUp, ArrowUpRight, Fire, Flag, Storefront, X } from "@phosphor-icons/react";
import { SITE_ID } from "@/lib/brands";
import { dismissGlassDialog, LiquidGlassLayers } from "@/components/motion/liquid-glass";
import { offerClickInit, quoteAvailable, quoteBrand, quoteCategory, quoteDelivery, quoteInventory, quotePeriod, quoteProductHref, searchClickContext, type SearchClickContext } from "@/lib/brand-quotes";
import { money, exactTime, relativeTime } from "@/lib/format";
import { WARRANTY_LABELS } from "@/lib/catalog";
import { fetchGroupShopOffers } from "@/lib/group-offers";
import {
  QUICK_FEEDBACK_OPTIONS,
  buildQuickFeedbackPayload,
  submitQuickFeedback,
  type QuickFeedbackKind,
} from "@/lib/offer-feedback";
import { PlatformIcon } from "@/components/platform-icon";
import { handleShopOutboundAuxClick, handleShopOutboundClick } from "@/components/shop-risk-modal";
import { highlightMatchSegments } from "@/lib/search";
import type { ContextualAds, Offer, OfferGroup } from "@/lib/types";
import { SponsorGroup } from "@/components/sponsor-group";

type Quote = { offer: Offer; slug: string; name?: string; group?: OfferGroup; position?: number };
type Activity = { window_days: number; end_at: string; items: { offer_id: number; click_count: number }[] };
type QuoteActivity = { count: number; endAt: string } | null;
const apiBase = process.env.NEXT_PUBLIC_API_BASE_URL || "";
const isMarketTable = SITE_ID === "pricememo" || SITE_ID === "aiprice";
const isPrimaryMarket = SITE_ID === "pricememo";
const MOBILE_SPONSOR_AFTER_OFFERS = 3;

function ResponsiveLabel({ full, short }: { full: string; short: string }) {
  if (!isPrimaryMarket) return <>{full}</>;
  return (
    <>
      <span className="quote-label-full">{full}</span>
      <span className="quote-label-short" aria-hidden="true">{short}</span>
    </>
  );
}

function Visit({ offer, compact = false, clickContext }: { offer: Offer; compact?: boolean; clickContext?: SearchClickContext }) {
  if (!offer.source_url) return <span className="quote-no-link">暂无原站链接</span>;
  const recordClick = () => {
    void fetch(`${apiBase}/api/v1/offers/${offer.id}/click`, offerClickInit(clickContext)).catch(() => {});
  };
  const visitTarget = {
    url: offer.source_url,
    shopName: offer.shop_name,
    itemName: offer.original_name,
    offerId: offer.id,
    productSlug: offer.product_slug,
    onConfirmClick: recordClick,
  };
  return <a className="quote-visit" href={offer.source_url} target="_blank" rel="nofollow noreferrer" onClick={(event) => {
    handleShopOutboundClick(event, visitTarget);
  }} onAuxClick={(event) => {
    handleShopOutboundAuxClick(event, visitTarget);
  }} aria-label={`去原站下单：${offer.shop_name} · ${offer.original_name}（新窗口打开）`}>{compact ? <ResponsiveLabel full="去原站下单" short="下单" /> : "去原站下单"}<ArrowUpRight size={14} aria-hidden /></a>;
}

function Caution({ offer, compact = false }: { offer: Offer; compact?: boolean }) {
  if (offer.is_comparable && offer.is_trusted_price) return null;
  const full = !offer.is_comparable ? "相关商品 · 不直接比价" : "价格偏离同类报价";
  const short = !offer.is_comparable ? "相关商品" : "偏离低价";
  return <span className="quote-caution">{compact ? <ResponsiveLabel full={full} short={short} /> : full}</span>;
}

function Heat({ activity, grouped, failed }: { activity?: QuoteActivity; grouped: boolean; failed: boolean }) {
  return <span className="quote-heat" data-has-value={Boolean(activity)} title={`${grouped ? "本组同款商品各店铺" : "这条店铺报价"}最近 7 天访问原站次数，非销量。${activity ? `统计截至 ${exactTime(activity.endAt)}` : ""}`}><Fire size={13} aria-hidden /><span><span className="sr-only">{grouped ? "同款各店合计" : "该报价"}近 7 天访问原站次数 </span><span className="quote-heat-label" aria-hidden>近7天访问 </span><b>{activity ? activity.count.toLocaleString("zh-CN") : failed || activity === null ? "暂不可用" : "加载中"}</b></span></span>;
}

export function QuoteDetails({ quote, view, snapshotId, filterQuery, onClose, sponsor, standalone = false }: { quote: Quote; view: "shops" | "description"; snapshotId?: number | null; filterQuery: string; onClose?: () => void; sponsor?: ContextualAds["detail"]; standalone?: boolean }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const contentRef = useRef<HTMLDivElement>(null);
  const dismiss = () => {
    if (onClose) dismissGlassDialog(dialog.current, onClose);
    else dialog.current?.close();
  };
  const header = useRef<HTMLElement>(null);
  const shopList = useRef<HTMLElement>(null);
  const riskNote = useRef<HTMLParagraphElement>(null);
  const [atShops, setAtShops] = useState(false);
  const [shops, setShops] = useState<Offer[] | null>(quote.group && quote.group.offer_count > 1 ? null : [quote.offer]);
  const [description, setDescription] = useState(quote.offer.original_description || "");
  const [descriptionImages, setDescriptionImages] = useState(quote.offer.description_images || []);
  const [descriptionLoaded, setDescriptionLoaded] = useState(Boolean(quote.offer.original_description));
  const [failed, setFailed] = useState(false);
  const [descriptionFailed, setDescriptionFailed] = useState(false);
  const [refreshed, setRefreshed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [submittingFeedback, setSubmittingFeedback] = useState<QuickFeedbackKind | null>(null);
  const [sentFeedback, setSentFeedback] = useState<QuickFeedbackKind[]>([]);
  const [feedbackNotice, setFeedbackNotice] = useState<{ tone: "success" | "warning" | "danger"; text: string } | null>(null);
  const feedbackGenRef = useRef(0);
  const canJump = isPrimaryMarket && !standalone && view === "description";
  useEffect(() => {
    feedbackGenRef.current += 1;
    setSubmittingFeedback(null);
    setSentFeedback([]);
    setFeedbackNotice(null);
  }, [quote.offer.id]);
  const handleQuickFeedback = async (kind: QuickFeedbackKind) => {
    if (submittingFeedback || sentFeedback.includes(kind)) return;
    const gen = feedbackGenRef.current;
    setSubmittingFeedback(kind);
    setFeedbackNotice(null);
    const status = await submitQuickFeedback(
      apiBase,
      buildQuickFeedbackPayload({
        offerId: quote.offer.id,
        productSlug: quote.offer.product_slug || quote.slug,
        kind,
      }),
    );
    if (feedbackGenRef.current !== gen) return;
    setSubmittingFeedback(null);
    if (status === "sent") {
      setSentFeedback((prev) => (prev.includes(kind) ? prev : [...prev, kind]));
      setFeedbackNotice({
        tone: "success",
        text: kind === "misclassified"
          ? "已收到分类纠错，已加入优先复审队列。"
          : "已收到异常反馈，将在后台优先核验。",
      });
    } else if (status === "limited") {
      setFeedbackNotice({ tone: "warning", text: "反馈过于频繁，请稍后再试。" });
    } else {
      setFeedbackNotice({ tone: "danger", text: "反馈提交失败，请稍后重试。" });
    }
  };
  useEffect(() => {
    const panel = dialog.current;
    const toolbar = header.current;
    const prices = shopList.current;
    if (!canJump || !atShops || !panel || !toolbar || !prices) return;
    // Descriptions, images and multi-shop prices can arrive after the click.
    // Keep the warning in view until the reader takes over scrolling.
    let alignedTop = panel.scrollTop;
    const align = () => {
      const top = toolbar.getBoundingClientRect().bottom + 12;
      const listTop = prices.getBoundingClientRect().top;
      const noteTop = riskNote.current?.getBoundingClientRect().top ?? listTop;
      // On short screens, keep the heading and the first shop together even
      // when a multi-line notice cannot fit above both of them.
      const first = prices.querySelector("li");
      const reveal = first ? first.getBoundingClientRect().bottom - panel.getBoundingClientRect().bottom + 12 : 0;
      panel.scrollTop += Math.min(listTop - top, Math.max(noteTop - top, reveal));
      alignedTop = panel.scrollTop;
    };
    align();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(align);
    if (contentRef.current) observer?.observe(contentRef.current);
    observer?.observe(panel);
    const handleScroll = () => {
      if (Math.abs(panel.scrollTop - alignedTop) < 1) return;
      observer?.disconnect();
      if (panel.scrollTop <= 1) setAtShops(false);
    };
    panel.addEventListener("scroll", handleScroll, { passive: true });
    return () => {
      panel.removeEventListener("scroll", handleScroll);
      observer?.disconnect();
    };
  }, [canJump, atShops]);

  const jumpToSection = () => {
    if (atShops && dialog.current) {
      dialog.current.scrollTop = 0;
    } else {
      shopList.current?.focus({ preventScroll: true });
    }
    setAtShops(!atShops);
  };
  useEffect(() => {
    if (standalone) return;
    const node = dialog.current;
    const previous = document.activeElement as HTMLElement | null;
    node?.showModal();
    return () => { node?.close(); previous?.focus(); };
  }, [standalone]);
  useEffect(() => {
    if (standalone) return;
    let active = true;
    setFailed(false);
    setDescriptionFailed(false);
    setDescription(quote.offer.original_description || "");
    setDescriptionImages(quote.offer.description_images || []);
    setDescriptionLoaded(Boolean(quote.offer.original_description));
    setShops(null);
    if (quote.group && quote.group.offer_count > 1) {
      void fetchGroupShopOffers(quote.slug, quote.group.fingerprint, filterQuery, snapshotId)
        .then((result) => { if (active) { setShops(result.items); setRefreshed(result.refreshed); } })
        .catch(() => { if (active) { setFailed(true); setShops([quote.offer]); } });
    } else setShops([quote.offer]);
    if (!quote.offer.original_description && quote.offer.description_available) {
      void fetch(`${apiBase}/api/v1/offers/${quote.offer.id}/description`)
        .then((response) => response.ok ? response.json() : Promise.reject(new Error("description")))
        .then((result: { original_description: string; description_images?: string[] }) => {
          if (active) { setDescription(result.original_description); setDescriptionImages(result.description_images || []); setDescriptionLoaded(true); }
        })
        .catch(() => { if (active) setDescriptionFailed(true); });
    }
    return () => { active = false; };
  }, [quote, snapshotId, filterQuery, attempt, standalone]);
  const displayedShops = standalone ? [quote.offer] : shops;
  const displayedDescription = standalone ? quote.offer.original_description : description;
  const displayedImages = (standalone ? quote.offer.description_images || [] : descriptionImages)
    .filter((url) => url.startsWith("https://img.kmdian.com/"));
  let descriptionFallback = "来源未提供商品描述。";
  if (!standalone) {
    if (descriptionFailed) descriptionFallback = "原文暂时无法加载。";
    else if (quote.offer.description_available && !descriptionLoaded) descriptionFallback = "正在读取原文…";
  }
  const Subheading = standalone ? "h2" : "h3";
  const clickContext = quote.position ? searchClickContext(filterQuery, quote.position) : undefined;
  const shopSection = <section ref={shopList} tabIndex={canJump ? -1 : undefined} aria-label="店铺报价">
      <Subheading className="quote-detail-section-title">店铺报价</Subheading>
      {refreshed && <p role="status">报价已更新，下方为最新店铺数据；页面上的报价仍为打开时记录。</p>}
      {failed && <p role="alert">其他店铺暂时无法加载，先显示当前店铺。<button onClick={() => setAttempt((value) => value + 1)}>重试</button></p>}
      {displayedShops ? displayedShops.length ? <ul className="quote-shop-list">{displayedShops.map((offer) => <li key={offer.id}><div className="quote-shop-summary"><Link prefetch={false} href={`/shops/${encodeURIComponent(offer.shop_token)}`}>{offer.shop_name}</Link><div className="quote-shop-meta"><span>{quoteInventory(offer)}</span><span>{offer.source_platform_label}</span><time dateTime={offer.observed_at} title={exactTime(offer.observed_at)} suppressHydrationWarning>{relativeTime(offer.observed_at)}确认</time></div></div><strong>{money(offer.price, offer.currency)}</strong><Visit offer={offer} clickContext={clickContext} /></li>)}</ul> : <p role="status">当前条件下没有店铺报价。</p> : <p role="status">正在读取店铺报价…</p>}
  </section>;
  const descriptionSection = <section aria-label="商品详情">
      <Subheading className="quote-detail-section-title">商品原文</Subheading>
      {(displayedDescription || !displayedImages.length) && <p className="quote-description">{displayedDescription || descriptionFallback}</p>}
      {displayedImages.length > 0 && <div className="quote-description-images">{displayedImages.map((url, index) =>
        <a key={url} href={url} target="_blank" rel="nofollow noreferrer"><img src={url} alt={`商品详情图片 ${index + 1}`} loading="lazy" decoding="async" referrerPolicy="no-referrer" /></a>
      )}</div>}
      {descriptionFailed && <button className="quote-more" onClick={() => setAttempt((value) => value + 1)}>重试原文</button>}
      {quote.offer.risk_flags.length > 0 && <p ref={riskNote} className="quote-detail-warning">商品说明提到：{quote.offer.risk_flags.join("、")}</p>}
  </section>;
  const Heading = standalone ? "h1" : "h2";
  const stickyToolbar = isPrimaryMarket && !standalone;
  const title = <Heading id="quote-dialog-title">{quote.offer.original_name}</Heading>;
  const content = <div ref={contentRef} className="quote-dialog-inner">
      <header ref={header}>
        <div>
          <p>{quote.name || quoteBrand(quote.slug)} · {quoteCategory(quote.offer)}</p>
          {!stickyToolbar && title}
        </div>
        {canJump && (
          <button type="button" className="quote-section-jump" onClick={jumpToSection}>
            {atShops ? <>回到原文<ArrowUp aria-hidden size={15} weight="bold" /></> : <>看店铺报价<ArrowDown aria-hidden size={15} weight="bold" /></>}
          </button>
        )}
        {!standalone && <button type="button" autoFocus className="quote-close" onClick={dismiss} aria-label="关闭报价详情"><X size={22} /></button>}
      </header>
      {stickyToolbar && title}
      <div className={`quote-detail-overview${sponsor ? " has-sponsor" : ""}${sponsor && sponsor.length > 1 ? " has-sponsor-group" : ""}`}>
        <div className="quote-detail-facts">
          <Caution offer={quote.offer} />
          {quote.offer.low_price_warning && <p className="quote-detail-warning">{quote.offer.low_price_warning}</p>}
          <p className="quote-detail-terms">质保：{WARRANTY_LABELS[quote.offer.warranty] || quote.offer.warranty} · {quote.offer.auto_delivery === true ? "自动发货" : quote.offer.auto_delivery === false ? "人工交付" : "交付方式未提供"}</p>
          <div className="quote-live-actions">
            <div className="quote-live-feedback-group">
              <span className="quote-live-feedback-label">
                <Flag size={13} aria-hidden="true" />
                异常反馈
              </span>
              {QUICK_FEEDBACK_OPTIONS.map((option) => {
                const alreadySent = sentFeedback.includes(option.key);
                const busy = submittingFeedback === option.key;
                return (
                  <button
                    key={option.key}
                    type="button"
                    disabled={Boolean(submittingFeedback) || alreadySent}
                    onClick={() => void handleQuickFeedback(option.key)}
                    className={`offer-feedback-chip${alreadySent ? " is-sent" : ""}`}
                  >
                    {busy ? "提交中…" : alreadySent ? `已反馈${option.label}` : option.label}
                  </button>
                );
              })}
            </div>
          </div>
          {feedbackNotice && (
            <p
              role={feedbackNotice.tone === "success" ? "status" : "alert"}
              className={`quote-live-feedback-notice is-${feedbackNotice.tone}`}
            >
              {feedbackNotice.text}
            </p>
          )}
        </div>
        {sponsor && <SponsorGroup items={sponsor} className="quote-detail-sponsor quote-detail-sponsor-desktop" />}
      </div>
      {view === "description"
        ? <>{descriptionSection}{shopSection}{sponsor && <SponsorGroup items={sponsor} className="quote-detail-sponsor quote-detail-sponsor-mobile" />}</>
        : <>{shopSection}{sponsor && <SponsorGroup items={sponsor} className="quote-detail-sponsor quote-detail-sponsor-mobile" />}{descriptionSection}</>}
    </div>;
  if (standalone) return <section className="quote-dialog quote-detail-page" aria-labelledby="quote-dialog-title">{content}</section>;
  return <dialog ref={dialog} className="quote-dialog" aria-labelledby="quote-dialog-title" onCancel={(event) => { event.preventDefault(); dismiss(); }} onClick={(event) => { if (event.target === event.currentTarget) dismiss(); }}>
    <LiquidGlassLayers variant="dialog" />
    {content}
  </dialog>;
}

export function BrandQuotes({ groups, offers, productSlug = "", snapshotId, filterQuery = "", footer, contextAds }: { groups?: OfferGroup[]; offers?: Offer[]; productSlug?: string; snapshotId?: number | null; filterQuery?: string; footer: ReactNode; contextAds?: ContextualAds }) {
  const quotes: Quote[] = groups ? groups.map((group, index) => ({ offer: group.representative, slug: group.product_slug || productSlug, name: group.product_name, group, position: index + 1 })) : (offers || []).map((offer, index) => ({ offer, slug: offer.product_slug || productSlug, name: offer.product_name, position: index + 1 }));
  const [selected, setSelected] = useState<{ quote: Quote; view: "shops" | "description" } | null>(null);
  const [activity, setActivity] = useState<Record<number, QuoteActivity>>({});
  const activityCache = useRef<Record<number, QuoteActivity>>({});
  const [heatFailed, setHeatFailed] = useState(false);
  const activityKey = quotes.map((quote) => quote.offer.id).join(",");
  const grouped = Boolean(groups);
  useEffect(() => {
    const controller = new AbortController();
    const missing = [...new Set(activityKey.split(",").filter(Boolean).map(Number))].filter((id) => !(id in activityCache.current));
    if (!missing.length) return;
    setHeatFailed(false);
    const timeout = setTimeout(() => { controller.abort(); setHeatFailed(true); }, 15000);
    void (async () => {
      for (let offset = 0; offset < missing.length; offset += 100) {
        const ids = missing.slice(offset, offset + 100);
        const query = new URLSearchParams({ grouped: String(grouped) });
        ids.forEach((id) => query.append("offer_id", String(id)));
        const response = await fetch(`${apiBase}/api/v1/offers/activity?${query}`, { signal: controller.signal });
        if (!response.ok) throw new Error("activity");
        const result = await response.json() as Activity;
        if (result.window_days !== 7 || !Array.isArray(result.items)) throw new Error("activity schema");
        if (controller.signal.aborted) return;
        const next = { ...activityCache.current };
        ids.forEach((id) => { next[id] = null; });
        result.items.forEach((item) => { next[item.offer_id] = { count: item.click_count, endAt: result.end_at }; });
        activityCache.current = next;
        setActivity(next);
      }
    })().catch(() => { if (!controller.signal.aborted) setHeatFailed(true); }).finally(() => clearTimeout(timeout));
    return () => { clearTimeout(timeout); controller.abort(); };
  }, [activityKey, grouped]);
  const matchSnippet = (quote: Quote) => quote.offer.match_snippet ? (
    <button
      type="button"
      className="quote-match-snippet"
      onClick={() => setSelected({ quote, view: "description" })}
      title="点击查看完整商品原文"
    >
      <span className="quote-match-tag">详情</span>
      <span className="quote-match-text">
        {highlightMatchSegments(quote.offer.match_snippet, quote.offer.match_terms || []).map((segment, index) =>
          segment.matched ? <mark key={index}>{segment.text}</mark> : <span key={index}>{segment.text}</span>
        )}
      </span>
    </button>
  ) : null;
  const categoryMeta = (offer: Offer) => {
    const period = quotePeriod(offer);
    if (!isPrimaryMarket) return <span>{quoteCategory(offer)}</span>;
    return (
      <span className="quote-delivery-meta">
        <span>{quoteDelivery(offer)}</span>
        <span className={period.known ? "quote-period-known" : "quote-period-unknown"}> · {period.label}</span>
      </span>
    );
  };
  const identity = (quote: Quote) => <div className="quote-identity"><div className="quote-product-label">{quote.slug ? <Link prefetch={false} href={quoteProductHref(quote.slug, filterQuery)}>{quote.name || quoteBrand(quote.slug)}</Link> : <span>商品报价</span>}{categoryMeta(quote.offer)}</div><h3>{isPrimaryMarket ? <button type="button" className="quote-title-trigger" onClick={() => setSelected({ quote, view: "description" })}>{quote.offer.original_name}</button> : quote.offer.original_name}</h3>{matchSnippet(quote)}<Caution offer={quote.offer} compact />{isMarketTable && <span className="quote-inline-shop">{shop(quote)}</span>}</div>;
  const shop = (quote: Quote, showObservation = false) => (
    <>
      <Link prefetch={false} className="quote-shop" href={`/shops/${encodeURIComponent(quote.offer.shop_token)}`}>
        {showObservation ? <span className="quote-shop-name">{quote.offer.shop_name}</span> : quote.offer.shop_name}
      </Link>
      {showObservation && (
        <span className="quote-mobile-meta">
          <time dateTime={quote.offer.observed_at} title={exactTime(quote.offer.observed_at)} suppressHydrationWarning>{relativeTime(quote.offer.observed_at)}</time>
          {heat(quote)}
        </span>
      )}
    </>
  );
  const stock = (quote: Quote) => {
    const label = quoteInventory(quote.offer);
    const available = quoteAvailable(quote.offer);
    if (isPrimaryMarket && available && quote.offer.stock_count === null) {
      return <span className="quote-stock is-available">有货<span className="quote-stock-unknown"> · 数量未提供</span></span>;
    }
    return <span className={`quote-stock ${available ? "is-available" : ""}`}>{label.split(/(\d+)/).map((part, index) => index % 2 ? <b className="quote-stock-count" key={index}>{part}</b> : part)}</span>;
  };
  const heat = (quote: Quote) => <Heat activity={activity[quote.offer.id]} grouped={grouped} failed={heatFailed} />;
  const price = (quote: Quote) => <strong className="quote-price">{money(quote.offer.price, quote.offer.currency)}</strong>;
  const purchase = (quote: Quote) => quote.group && quote.group.shop_count > 1
    ? <button type="button" className="quote-visit" onClick={() => setSelected({ quote, view: "shops" })} aria-haspopup="dialog" aria-label={`去原站下单，选店 · ${quote.group.shop_count} 家，${quote.offer.original_name}`}><ResponsiveLabel full="去原站下单" short={`选店 · ${quote.group.shop_count} 家`} /><Storefront size={14} aria-hidden /></button>
    : <Visit offer={quote.offer} compact clickContext={quote.position ? searchClickContext(filterQuery, quote.position) : undefined} />;
  const more = (quote: Quote) => <button type="button" className={`quote-more${isMarketTable ? " quote-compare" : ""}`} onClick={() => setSelected({ quote, view: "shops" })} aria-label={`查看 ${quote.offer.original_name} 的同款店铺报价`}>{quote.group && quote.group.shop_count > 1 ? <>同款 <b className="quote-shop-count">{quote.group.shop_count}</b> 家</> : "商品详情"}</button>;
  const details = (quote: Quote) => <button type="button" className="quote-more quote-details" onClick={() => setSelected({ quote, view: "description" })} aria-label={`查看 ${quote.offer.original_name} 的商品详情`}><ResponsiveLabel full="商品详情" short="详情" /></button>;
  const updated = (quote: Quote) => <time className="quote-updated" dateTime={quote.offer.observed_at} title={exactTime(quote.offer.observed_at)} suppressHydrationWarning>{relativeTime(quote.offer.observed_at)}更新</time>;
  let body: ReactNode;
  if (isMarketTable) {
    const mobileToolbarSponsor = contextAds?.toolbar;
    const sponsorInsertAfter = Math.min(MOBILE_SPONSOR_AFTER_OFFERS, quotes.length) - 1;
    body = <div className="quote-market-table"><table>
      <caption className="sr-only">商品、展示店铺价格、库存和近期热度</caption>
      <thead><tr>
        <th scope="col">商品 / 分类</th><th scope="col">店铺</th><th scope="col">报价</th><th scope="col">库存</th>
        <th scope="col">商品热度{SITE_ID === "pricememo" && <small title="最近 7 天访问原站次数，非销量">近 7 天访问</small>}</th>
        <th scope="col">来源</th>
      </tr></thead><tbody>{quotes.flatMap((quote, index) => {
      const row = (
        <tr key={quote.offer.id}>
          <td>{identity(quote)}{updated(quote)}</td>
          <td>
            {shop(quote, isPrimaryMarket)}
            <small>{quote.offer.source_platform_label}</small>
          </td>
          <td>{price(quote)}</td>
          <td>{stock(quote)}</td>
          <td>{heat(quote)}</td>
          <td>
            <div className="quote-market-actions">
              {purchase(quote)}
              {quote.group && quote.group.shop_count > 1 && more(quote)}
              {details(quote)}
            </div>
          </td>
        </tr>
      );
      if (mobileToolbarSponsor && index === sponsorInsertAfter) {
        return [
          row,
          <tr key="mobile-toolbar-sponsor" className="quote-mobile-sponsor-row">
            <td colSpan={6}><SponsorGroup items={mobileToolbarSponsor} className="directory-sponsor directory-sponsor-mobile" /></td>
          </tr>,
        ];
      }
      return [row];
    })}</tbody></table></div>;
  } else if (SITE_ID === "aisi") {
    const brands = [...new Set(quotes.map((quote) => quoteBrand(quote.slug)))];
    body = <div className="quote-brand-sections">{brands.map((brand) => <section className="quote-brand-section" key={brand}><header><PlatformIcon platform={brand} size={25} /><h2>{brand}</h2><span>商品报价</span></header><div>{quotes.filter((quote) => quoteBrand(quote.slug) === brand).map((quote) => <article className="quote-editorial" key={quote.offer.id}><div className="quote-editorial-main">{identity(quote)}<div className="quote-editorial-seller">{shop(quote)}{updated(quote)}</div></div><div className="quote-editorial-price">{price(quote)}{stock(quote)}</div><footer>{heat(quote)}<div>{more(quote)}{purchase(quote)}</div></footer></article>)}</div></section>)}</div>;
  } else if (SITE_ID === "pricein") {
    body = <div className="quote-shelf">{quotes.map((quote) => <article className="quote-product-card" key={quote.offer.id}><header><PlatformIcon platform={quoteBrand(quote.slug)} size={23} /><span>{quoteBrand(quote.slug)}</span><span>{quote.offer.delivery_type === "subscription_recharge" ? "代充" : quote.offer.delivery_type.includes("account") ? "账号" : "其他"}</span></header>{identity(quote)}<div className="quote-card-price">{price(quote)}{stock(quote)}</div><div className="quote-card-activity">{heat(quote)}{updated(quote)}</div><div className="quote-card-seller">{shop(quote)}{purchase(quote)}</div>{more(quote)}</article>)}</div>;
  } else {
    body = <div className="quote-directory">{quotes.map((quote) => <article className="quote-directory-entry" key={quote.offer.id}><div className="quote-directory-product"><PlatformIcon platform={quoteBrand(quote.slug)} size={26} />{identity(quote)}</div><div className="quote-directory-meta">{shop(quote)}{stock(quote)}{heat(quote)}{updated(quote)}</div><aside>{price(quote)}{purchase(quote)}{more(quote)}</aside></article>)}</div>;
  }
  return <div className={`brand-quotes brand-quotes-${SITE_ID}`}>
    <p className={isPrimaryMarket ? "sr-only" : "quote-data-note"}>价格与库存对应展示店铺。热度按{grouped ? "每组同款商品" : "每条店铺报价"}统计近 7 天原站访问次数，非销量。</p>
    {!isMarketTable && !(selected && contextAds?.detail) && contextAds?.feed && <SponsorGroup items={contextAds.feed} className="context-sponsor-feed" variant="inline" />}
    {body}{footer}
    {selected && <QuoteDetails quote={selected.quote} view={selected.view} snapshotId={snapshotId} filterQuery={filterQuery} sponsor={contextAds?.detail} onClose={() => setSelected(null)} />}
  </div>;
}
