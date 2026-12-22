"use client";

import Link from "next/link";
import { useState } from "react";
import { CaretDown, CaretRight } from "@phosphor-icons/react";
import { ProductCard, type HomeProduct } from "./product-card";
import { ProductHistoryPanel } from "./product-history-panel";
import { AppMark } from "./platform-icon";
import { SlidingThumb } from "@/components/motion/sliding-segments";
import { apiTimestamp, money } from "@/lib/format";

export function PriceSpotlight({ products }: { products: HomeProduct[] }) {
  const [slug, setSlug] = useState("chatgpt-plus");
  const [days, setDays] = useState(30);
  const product = products.find(p => p.slug === slug) ?? products[0];
  if (!product) return null;

  return (
    <section className="price-spotlight" aria-label="商品价格走势">
      <div className="spotlight-header">
        <label className="spotlight-product">
          <AppMark platform={product.brand} />
          <span>{product.display_name}</span><CaretDown size={15} weight="bold" aria-hidden="true" />
          <select aria-label="切换走势商品" value={product.slug} onChange={e => setSlug(e.target.value)}>
            {products.map(p => <option key={p.slug} value={p.slug}>{p.display_name}</option>)}
          </select>
        </label>
        <div className="segments" role="group" aria-label="走势时间范围">
          <SlidingThumb activeKey={days} />
          {[7, 30, 90].map(n => (
            <button type="button" key={n} aria-pressed={days === n} onClick={() => setDays(n)}>{n} 天</button>
          ))}
        </div>
      </div>
      <div className="spotlight-value">
        <strong data-empty={product.lowest_price === null || undefined}>{money(product.lowest_price, product.price_currency)}</strong>
        <span>{product.in_stock_count} 条有货</span>
        <Link prefetch={false} href={`/products/${encodeURIComponent(product.slug)}`} className="text-action">
          查看报价<CaretRight weight="bold" size={14} aria-hidden="true" />
        </Link>
      </div>
      <ProductHistoryPanel key={product.slug} slug={product.slug} days={days} />
    </section>
  );
}

const sorts = ["综合", "低价优先", "最近更新"] as const;
type Sort = typeof sorts[number];

export function sortQuotes(products: HomeProduct[], sort: Sort) {
  if (sort === "综合") return products;
  const rank = (p: HomeProduct) => sort === "最近更新"
    ? -(apiTimestamp(p.last_updated_at ?? "") || 0)
    : p.lowest_price === null ? Infinity : Number(p.lowest_price);
  return [...products].sort((a, b) => rank(a) - rank(b));
}

export function CurrentQuotes({ products, now }: { products: HomeProduct[]; now: number }) {
  const [sort, setSort] = useState<Sort>("综合");
  const sorted = sortQuotes(products, sort);
  return (
    <>
      <div className="home-section-heading">
        <h2 id="home-quotes-title">当前报价</h2>
        <div className="segments" role="group" aria-label="报价排序">
          <SlidingThumb activeKey={sort} />
          {sorts.map(option => (
            <button type="button" key={option} aria-pressed={sort === option} onClick={() => setSort(option)}>{option}</button>
          ))}
        </div>
        <Link href="/products" className="text-action">全部报价<CaretRight size={14} weight="bold" aria-hidden="true" /></Link>
      </div>
      <div className="home-product-list">
        <div className="home-product-columns" aria-hidden="true">
          <span>商品</span><span>来源店铺</span><span>库存</span><span>最近更新</span><span>有货观测价</span><span />
        </div>
        <span className="sr-only" role="status">{sort}排序，显示 {Math.min(8, sorted.length)} 个商品</span>
        {sorted.slice(0, 8).map(product => <ProductCard key={product.slug} product={product} now={now} />)}
      </div>
    </>
  );
}
