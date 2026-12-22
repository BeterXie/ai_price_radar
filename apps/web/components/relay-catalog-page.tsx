import Link from "next/link";
import { ListBullets, SquaresFour } from "@phosphor-icons/react/ssr";
import { AdSlot } from "@/components/ad-slot";
import { PlatformIcon } from "@/components/platform-icon";
import { JsonLd, breadcrumbJsonLd } from "@/components/structured-data";
import { getMeta, getRelayStations } from "@/lib/api";
import { brandCatalogPath, isAuxiliaryCategory, PRODUCT_CATEGORIES, RELAY_CATALOG_HREF } from "@/lib/catalog";
import { RelayStationCard } from "@/components/relay-station-card";
import { RelayRefresh } from "@/components/relay-refresh";
import { RelayRetryFallback } from "@/components/relay-retry-fallback";
import { CatalogScrollNav } from "@/components/catalog-scroll-nav";
import { SlidingGroup } from "@/components/motion/sliding-segments";
import { single, type RawSearchParams } from "@/components/product-workspace";
import { SITE_ID, IS_PRIMARY_SITE } from "@/lib/brands";
import { BrandRelayFrame } from "./brand-content";

export async function RelayCatalogPage({ rawParams, basePath }: { rawParams: RawSearchParams; basePath: "/products" | "/relays" }) {
  const requestedView = single(rawParams, "view");
  const view = requestedView === "card" || (!requestedView && ["aisi", "pricein"].includes(SITE_ID)) ? "card" : "list";
  const viewHref = (mode: "list" | "card") => {
    const query = new URLSearchParams();
    if (basePath === "/products") query.set("brand", "中转站");
    query.set("view", mode);
    return `${basePath}${query.size ? `?${query}` : ""}`;
  };
  const [relays, meta] = await Promise.all([
    getRelayStations().catch(() => null),
    getMeta().catch(() => null),
  ]);
  const enabled = relays ? relays.enabled : meta?.relay_hub_enabled !== false;
  const stations = relays?.items ?? [];
  const initialNow = Date.now();

  return (
    <main id="main-content" className="shell brand-relay-page" data-vds-schema="v3.1" data-vds-layer="field" data-vds-action="scope-rails directory-cards evidence-disclaimer">
      <JsonLd data={breadcrumbJsonLd([
        { name: "首页", path: "/" },
        { name: "AI 商品报价", path: "/products" },
        { name: "中转站", path: "/relays" },
      ])} />
      <BrandRelayFrame count={relays ? stations.length : null}>
      {IS_PRIMARY_SITE && <section className="relay-brand-switcher border-b border-[color:var(--line-strong)] py-4" aria-label="平台切换">
        <CatalogScrollNav className="filter-rail" label="品牌与商品筛选" activeKey="中转站">
          <span className="filter-label">品牌</span>
          <div className="filter-group">
            <Link href="/products" prefetch={false} className="filter-chip filter-all"><PlatformIcon platform="" />全部</Link>
            <div className="filter-options">
              {PRODUCT_CATEGORIES.map((brand) => (
                <Link key={brand} href={brandCatalogPath(brand)} rel={isAuxiliaryCategory(brand) ? "nofollow" : undefined} prefetch={false} className="filter-chip">
                  <PlatformIcon platform={brand} />{brand}
                </Link>
              ))}
              <Link href={RELAY_CATALOG_HREF} aria-current="page" className="filter-chip"><PlatformIcon platform="中转站" />中转站</Link>
            </div>
          </div>
        </CatalogScrollNav>
      </section>}

      <div className="content-stage py-5 sm:py-6">
        <AdSlot placement="relay_hub" limit={IS_PRIMARY_SITE ? 6 : 2} variant="sponsor" className="mb-6" />

        {!enabled ? (
          <section className="empty-state" role="status">
            {IS_PRIMARY_SITE ? <h1 className="text-2xl font-semibold text-[color:var(--ink)]">中转站专区暂未开放</h1> : <h2 className="text-2xl font-semibold text-[color:var(--ink)]">中转站专区暂未开放</h2>}
            <p className="mt-3 text-sm leading-6">运营者已暂时关闭该专区。可以先浏览报价目录中的“中转 / 反代”形态商品。</p>
            <Link href="/products?comparable=false&delivery_type=relay_api" className="button-primary mt-6">查看中转类报价</Link>
          </section>
        ) : !relays ? (
          <RelayRetryFallback advertiseEnabled={Boolean(meta?.advertise_enabled)} />
        ) : stations.length === 0 ? (
          <section className="empty-state" role="status">
            {IS_PRIMARY_SITE ? <h1 className="text-2xl font-semibold text-[color:var(--ink)]">还没有收录中转站</h1> : <h2 className="text-2xl font-semibold text-[color:var(--ink)]">还没有收录中转站</h2>}
            <p className="mt-3 text-sm leading-6">
              如果你运营一个公开的 API 中转站，可以提交官网、Base URL 和检测密钥申请收录。
            </p>
            <div className="mt-6 flex flex-wrap gap-3">
              <Link href="/shops/submit?type=relay" className="button-primary">申请录入中转站</Link>
              <Link href="/products?comparable=false&delivery_type=relay_api" className="button-secondary">查看中转类报价</Link>
              {meta?.advertise_enabled ? <Link href="/advertise" className="button-secondary">申请收录 / 商务合作</Link> : null}
            </div>
          </section>
        ) : (
          <>
            <div className="relay-directory-toolbar">
              {IS_PRIMARY_SITE ? <h1>已收录中转站 <span>{stations.length}</span></h1> : <h2>已收录中转站 <span>{stations.length}</span></h2>}
              <div className="relay-directory-actions">
                <RelayRefresh />
                <Link href="/shops/submit?type=relay" className="button-secondary relay-apply">申请录入中转站</Link>
                <SlidingGroup role="group" ariaLabel="中转站展示方式" activeKey={view} className="relay-view-switch inline-flex items-center gap-1 rounded-xl border border-[color:var(--line)] bg-[color:var(--panel)] p-1 text-xs">
                  {(["list", "card"] as const).map((mode) => {
                    const ModeIcon = mode === "card" ? SquaresFour : ListBullets;
                    return (
                      <Link
                        key={mode}
                        href={viewHref(mode)}
                        scroll={false}
                        aria-label={mode === "card" ? "卡片展示" : "列表展示"}
                        aria-current={view === mode ? "true" : undefined}
                        className={`inline-flex min-h-11 items-center gap-1.5 rounded-lg px-3 font-semibold transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:var(--brand)] ${view === mode ? "bg-[color:var(--ink)] text-[color:var(--panel)]" : "text-[color:var(--muted)] hover:text-[color:var(--foreground)]"}`}
                      >
                        <ModeIcon size={16} aria-hidden />
                        {mode === "card" ? "卡片" : "列表"}
                      </Link>
                    );
                  })}
                </SlidingGroup>
              </div>
            </div>
            <p className="mt-2 text-xs leading-6 text-[color:var(--muted)]">每小时对各中转站当前配置的模型进行可用性、重复输入缓存率与「鹈鹕测智」SVG 2D 动画实测采样；点击缩略图可在隔离沙箱中全屏查看画作细节。</p>
            <div className="relay-grid mt-4" data-view={view}>
              {stations.map((station) => <RelayStationCard key={station.id} station={station} view={view} initialNow={initialNow} />)}
            </div>
            <details className="relay-directory-notes">
              <summary>检测指标与展示说明</summary>
              <p>稳定性与缓存：每小时对当前配置的模型运行一轮固定长输入短回复探测。首次请求记录可用性、站点 PING、响应总耗时与首字 P50；第二次重复相同输入（不附带前次答案）测量缓存读取比例。重复输入缓存率先排除零命中，再从近 24 小时非零有效样本中各去掉一个最高值和最低值，取剩余样本的算术平均（极值并列也只各去一条，至少需要 3 个非零有效样本）。该值仅反映固定测试口径，与真实业务流量按 Token 加权的缓存率不同。</p>
              <p>鹈鹕测智：每小时向同一配置模型发起一次独立绘图测试，要求输出「鹈鹕骑自行车」的 2D SVG 动画独立 HTML，并保留近 7 天最新 12 张实测作品。所有作品均在剥离主站权限的隔离沙箱（sandbox）中渲染，无法访问主站 Cookie 或发起外联请求，供直观对比不同站点同一模型的真实出图质量，不构成对上游模型身份的官方认证。</p>
              <p>站点 PING 为检测服务器到 API 的 TCP/TLS 建连耗时；可用率统计近 7 天首次请求的成功比例。历史条从旧到新，绿为成功、红为异常、黄为配置诊断、灰为无样本。赞助站点带有“赞助”标识并优先展示，其余按运营者设置的顺序排列。收录不构成推荐或担保。</p>
              <p>如需查看店铺出售的中转类商品，可浏览 <Link href="/products?comparable=false&delivery_type=relay_api" className="underline underline-offset-4">中转 / 反代商品报价</Link>。</p>
            </details>
          </>
        )}

      </div>
      </BrandRelayFrame>
    </main>
  );
}
