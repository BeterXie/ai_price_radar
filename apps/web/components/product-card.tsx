import Link from "next/link";
import { CaretRight } from "@phosphor-icons/react/ssr";
import { AppMark } from "@/components/platform-icon";
import type { ProductCard as ProductCardType } from "@/lib/types";
import { exactTime, money, relativeTime } from "@/lib/format";

export type HomeProduct = Pick<ProductCardType,
  "slug" | "display_name" | "brand" | "subtitle" | "in_stock_count" | "source_count" | "price_currency" | "lowest_price" | "last_updated_at"
>;

export function ProductCard({ product, now }: { product: HomeProduct; now: number }) {
  return (
    <Link prefetch={false} href={`/products/${encodeURIComponent(product.slug)}`} className="home-product-row">
      <div className="home-product-name">
        <AppMark platform={product.brand} />
        <div>
          <h3>{product.display_name}</h3>
          <p>{product.subtitle}</p>
        </div>
      </div>
      <span className="home-product-sources">{product.source_count} 家<span className="sr-only">店铺</span></span>
      <span className={`home-product-stock ${product.in_stock_count > 0 ? "is-available" : ""}`}>
        {product.in_stock_count > 0 ? <>{product.in_stock_count} 条有货</> : "暂无现货"}
      </span>
      <time className="home-product-updated" dateTime={product.last_updated_at || undefined} title={exactTime(product.last_updated_at)}>
        {relativeTime(product.last_updated_at, now)}
      </time>
      <span className="home-product-price" data-empty={product.lowest_price === null || undefined}><span className="sr-only">有货观测价 </span>{money(product.lowest_price, product.price_currency)}</span>
      <CaretRight className="home-product-arrow" size={16} aria-hidden="true" />
    </Link>
  );
}
