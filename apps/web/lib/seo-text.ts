import { BRAND, IS_PRIMARY_SITE } from "@/lib/brands";

/**
 * Concise brand suffix for HTML <title> templates.
 * Keeps visible BRAND.name ("AI Price Memory") untouched while staying under
 * Bing/Google title truncation thresholds.
 */
export const SEO_TITLE_BRAND = IS_PRIMARY_SITE ? "PriceMemo" : BRAND.name;

export const SOURCE_PRODUCT_MIN_INDEXABLE_OFFERS = 2;

export function isIndexableSourceProduct(offerCount: number | null | undefined): boolean {
  return (offerCount ?? 0) >= SOURCE_PRODUCT_MIN_INDEXABLE_OFFERS;
}

export const DEFAULT_META_DESCRIPTION =
  "聚合公开 AI 订阅、成品账号、官方直充与 API 中转商品报价，按品牌、交付形态、期限与质保对比价格、库存、店铺来源和最近更新时间。";

const GENERIC_DESCRIPTION_SUPPLEMENT =
  "支持查看各店铺当前价格、现货库存、交付方式、质保范围与最近更新时间，购买前请以商品原页面为准。";

const NEUTRAL_DESCRIPTION_SUPPLEMENT =
  "提供完整的背景说明、操作要点、实践建议与持续更新记录，方便快速检索与核对参考。";

const BOUNDARY_CHARS = /[：:｜|—\-，,。；;（(\s]/;

export type FormattedSeoTitle = string | { absolute: string };

function normalizeWhitespace(value: string | null | undefined): string {
  return (value || "").replace(/\s+/g, " ").trim();
}

function trimTrailingPunctuation(value: string): string {
  return value.replace(/[：:｜|—\-，,；;（(\s]+$/u, "").trim();
}

function sliceSafe(text: string, maxLength: number): string {
  if (text.length <= maxLength) return text;
  let end = maxLength;
  if (end > 0) {
    const lastCode = text.charCodeAt(end - 1);
    // Avoid splitting a UTF-16 surrogate pair in half.
    if (lastCode >= 0xd800 && lastCode <= 0xdbff) {
      end -= 1;
    }
  }
  return text.slice(0, end);
}

function truncateText(text: string, maxLength: number): string {
  if (text.length <= maxLength) return text;
  const slice = sliceSafe(text, maxLength);
  // Prefer breaking on a natural punctuation/space boundary in the second half.
  const minBoundary = Math.floor(maxLength * 0.55);
  let cutIndex = -1;
  for (let i = slice.length - 1; i >= minBoundary; i -= 1) {
    if (BOUNDARY_CHARS.test(slice[i])) {
      cutIndex = i;
      break;
    }
  }
  const candidate = cutIndex >= minBoundary ? trimTrailingPunctuation(slice.slice(0, cutIndex)) : trimTrailingPunctuation(slice);
  return candidate || slice.trim();
}

/**
 * Formats a page title for Next.js Metadata without altering visible H1 copy.
 * - Uses the layout template ("%s · PriceMemo") when the full title fits within maxLength.
 * - Omits the site suffix (via `{ absolute }`) when the title alone fits.
 * - Truncates cleanly at punctuation/word boundaries when the title alone exceeds maxLength.
 */
export function formatSeoTitle(rawTitle: string, maxLength = 60): FormattedSeoTitle {
  const clean = normalizeWhitespace(rawTitle);
  if (!clean) return { absolute: SEO_TITLE_BRAND };
  const suffixLength = ` · ${SEO_TITLE_BRAND}`.length;
  if (clean.length + suffixLength <= maxLength) return clean;
  if (clean.length <= maxLength) return { absolute: clean };
  return { absolute: truncateText(clean, maxLength) };
}

export function formatSeoTitleString(rawTitle: string, maxLength = 60): string {
  const result = formatSeoTitle(rawTitle, maxLength);
  return typeof result === "string" ? result : result.absolute;
}

function joinSentence(base: string, addition: string): string {
  const cleanBase = normalizeWhitespace(base);
  const cleanAdd = normalizeWhitespace(addition);
  if (!cleanBase) return cleanAdd;
  if (!cleanAdd || cleanBase.includes(cleanAdd)) return cleanBase;
  const hasTerminal = /[。！？.!?]$/.test(cleanBase);
  return `${cleanBase}${hasTerminal ? "" : "。"}${cleanAdd}`;
}

/**
 * Guarantees a non-empty meta description within Bing's sweet spot (default 65-155 chars).
 */
export function ensureMetaDescription(
  primary: string | null | undefined,
  fallback: string = DEFAULT_META_DESCRIPTION,
  supplement?: string,
  minLength = 65,
  maxLength = 155,
): string {
  const cleanPrimary = normalizeWhitespace(primary);
  const cleanFallback = normalizeWhitespace(fallback);
  const usesCustomFallback = Boolean(cleanFallback) && cleanFallback !== DEFAULT_META_DESCRIPTION;
  let text = cleanPrimary || cleanFallback || DEFAULT_META_DESCRIPTION;
  if (text.length < minLength && supplement) {
    text = joinSentence(text, supplement);
  }
  if (text.length < minLength && cleanFallback && cleanPrimary) {
    text = joinSentence(text, cleanFallback);
  }
  if (text.length < minLength) {
    text = joinSentence(text, usesCustomFallback ? NEUTRAL_DESCRIPTION_SUPPLEMENT : GENERIC_DESCRIPTION_SUPPLEMENT);
  }
  if (text.length < minLength) {
    text = joinSentence(text, usesCustomFallback ? NEUTRAL_DESCRIPTION_SUPPLEMENT : DEFAULT_META_DESCRIPTION);
  }
  if (text.length > maxLength) {
    const truncated = truncateText(text, maxLength - 1);
    text = /[。！？.!?…]$/.test(truncated) ? truncated : `${truncated}。`;
  }
  return text;
}
