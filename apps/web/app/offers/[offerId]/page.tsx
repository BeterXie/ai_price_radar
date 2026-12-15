import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { QuoteDetails } from "@/components/brand-quotes";
import { ShopSignalsSummary } from "@/components/shop-signals";
import { getOffer } from "@/lib/api";
import { quoteBrand } from "@/lib/brand-quotes";
import { getContextualAds } from "@/lib/contextual-ads";
import { SITE_URL } from "@/lib/site";
import { ensureMetaDescription, formatSeoTitle } from "@/lib/seo-text";

type Props = { params: Promise<{ offerId: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { offerId } = await params;
  const offer = await getOffer(offerId);
  const description = offer
    ? ensureMetaDescription(
        `查看 ${offer.shop_name} 在 ${offer.source_platform_label} 出售的「${offer.original_name}」公开报价、现货库存、交付形态、质保说明与最近更新时间，支持核对商品原文与同类产品比价。`,
      )
    : "该条 AI 订阅商品报价当前暂不可用或已下架，请返回报价目录查看同类标准产品的最新在售报价、库存状态与来源店铺。";
  return {
    title: offer ? formatSeoTitle(`${offer.original_name} · ${offer.shop_name}`) : "商品报价暂不可用",
    description,
    alternates: { canonical: `${SITE_URL}/offers/${encodeURIComponent(offerId)}` },
    robots: { index: false, follow: true },
  };
}

export default async function OfferPage({ params }: Props) {
  const { offerId } = await params;
  const offer = await getOffer(offerId);
  if (!offer) notFound();
  const slug = offer.product_slug || "";
  const ads = await getContextualAds(quoteBrand(slug));
  return <main id="main-content" className="shell py-8">
    <p className="mb-5 text-sm"><Link prefetch={false} href={slug ? `/products/${encodeURIComponent(slug)}` : "/products"}>← 查看同类商品比价</Link></p>
    <QuoteDetails quote={{ offer, slug, name: offer.product_name }} view="shops" filterQuery="" standalone sponsor={ads.detail} />
    <ShopSignalsSummary signals={offer.shop_signals} shopToken={offer.shop_token} />
  </main>;
}
