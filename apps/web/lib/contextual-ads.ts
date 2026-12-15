import { getAdSlots } from "./api";
import type { AdPlacement, AdSlotPublic, ContextualAds } from "./types";

const SIDRUNE_CLAUDE_TITLE = "Claude 多线路 0.25–4.5x";
const SIDRUNE_CLAUDE_DESCRIPTION = "Claude Code · 13 条自营线路 · 开票/对公 · 分组计费倍率，非官方折扣。";
const KMDIAN_DOMAIN = "kmdian.com";

/** Use the existing live campaign so terms, click attribution and expiry match the intake page. */
export async function getKmdianSponsor(): Promise<AdSlotPublic | undefined> {
  const slots = await getAdSlots("shop_submit", 1, KMDIAN_DOMAIN);
  if (!slots.enabled) return undefined;
  return slots.items.find((item) => {
    if (item.placement !== "shop_submit" || !URL.canParse(item.link_url)) return false;
    const link = new URL(item.link_url);
    return link.protocol === "https:" && (link.hostname === KMDIAN_DOMAIN || link.hostname.endsWith(`.${KMDIAN_DOMAIN}`));
  });
}

function catalogSponsor(items: AdSlotPublic[], brand: string): AdSlotPublic | undefined {
  const isSidrune = (item: AdSlotPublic) => item.sponsor_name.trim().toLowerCase() === "sidrune ai";
  const allowSidrune = !brand || brand === "Claude";
  const item = items.find((candidate) => allowSidrune || !isSidrune(candidate));
  if (!item || !isSidrune(item)) return item;
  return {
    ...item,
    title: item.title === "Claude API / Claude Code" ? SIDRUNE_CLAUDE_TITLE : item.title,
    description: item.description || SIDRUNE_CLAUDE_DESCRIPTION,
    image_url: item.image_url || "/sponsors/sidrune.svg",
  };
}

function catalogSponsors(items: AdSlotPublic[], brand: string): AdSlotPublic[] | undefined {
  const selected = items.map((item) => catalogSponsor([item], brand)).filter((item): item is AdSlotPublic => Boolean(item)).slice(0, 4);
  return selected.length ? selected : undefined;
}

/** Brand targeting is resolved on the server, including product detail routes. */
export async function getContextualAds(brand: string, fallbackPlacement?: AdPlacement): Promise<ContextualAds> {
  if (brand === "Claude" || brand === "OpenAI" || brand === "Gemini") {
    const prefix = brand.toLowerCase();
    const [feed, detail, fallback] = await Promise.all([
      getAdSlots(`${prefix}_feed`, 4),
      getAdSlots(`${prefix}_detail`, 4),
      fallbackPlacement ? getAdSlots(fallbackPlacement, 6) : Promise.resolve(null),
    ]);
    const feedItem = catalogSponsors(feed.items, brand) || catalogSponsors(fallback?.items || [], brand);
    const detailItem = catalogSponsors(detail.items, brand);
    const toolbar = feedItem || detailItem;
    return { feed: feedItem, detail: detailItem, ...(fallbackPlacement ? { toolbar } : {}) };
  }
  if (!fallbackPlacement) return {};
  const item = catalogSponsors((await getAdSlots(fallbackPlacement, 6)).items, brand);
  return { feed: item, toolbar: item };
}
