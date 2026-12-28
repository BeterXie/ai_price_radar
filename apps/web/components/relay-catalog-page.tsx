import Link from "next/link";
import { AdSlot } from "@/components/ad-slot";
import { RelaySponsorBoard } from "@/components/relay-sponsor-board";
import { JsonLd, breadcrumbJsonLd } from "@/components/structured-data";
import { getMeta, getRelayStations } from "@/lib/api";
import { RelayDirectory } from "@/components/relay-directory";
import { getRelaySnapshot, relaySnapshotStale } from "@/lib/relay-snapshot";
import { RelayRetryFallback } from "@/components/relay-retry-fallback";
import { single, type RawSearchParams } from "@/components/product-workspace";
import { SITE_ID, IS_PRIMARY_SITE } from "@/lib/brands";
import { BrandRelayFrame } from "./brand-content";

export async function RelayCatalogPage({ rawParams, basePath }: { rawParams: RawSearchParams; basePath: "/products" | "/relays" }) {
  const requestedView = single(rawParams, "view");
  const view = requestedView === "card" || (!requestedView && ["aisi", "pricein"].includes(SITE_ID)) ? "card" : "list";
  const snapshot = IS_PRIMARY_SITE ? await getRelaySnapshot() : null;
  const [relays, meta, sponsors] = IS_PRIMARY_SITE ? [
    snapshot?.relays ?? null,
    snapshot ? { advertise_enabled: snapshot.advertise_enabled, relay_hub_enabled: snapshot.relays.enabled } : null,
    snapshot?.sponsors ?? null,
  ] as const : await Promise.all([
    getRelayStations().catch(() => null),
    getMeta().catch(() => null),
    null,
  ]);
  const partners = sponsors?.enabled ? sponsors.items : [];
  const sglbl = partners.find((item) => item.sponsor_name === "SglblAPI");
  const enabled = relays ? relays.enabled : meta?.relay_hub_enabled !== false;
  const stale = snapshot ? relaySnapshotStale(snapshot) : false;
  const stations = (relays?.items ?? []).map(station => stale && station.health && !["disabled", "not_checked"].includes(station.health.status)
    ? { ...station, health: { ...station.health, status: "stale" as const } } : station);
  const initialNow = Date.now();

  return (
    <main id="main-content" className="shell brand-relay-page" data-vds-schema="v3.1" data-vds-layer="field" data-vds-action="scope-rails directory-cards evidence-disclaimer">
      <JsonLd data={breadcrumbJsonLd([
        { name: "首页", path: "/" },
        { name: "AI 商品报价", path: "/products" },
        { name: IS_PRIMARY_SITE ? "AI 服务" : "中转站", path: "/relays" },
      ])} />
      <BrandRelayFrame count={relays ? stations.length : null}>
      <div className="content-stage py-5 sm:py-6">
        {IS_PRIMARY_SITE
          ? <RelaySponsorBoard items={partners} advertiseEnabled={Boolean(meta?.advertise_enabled)} />
          : <AdSlot placement="relay_hub" limit={2} variant="sponsor" className="mb-6" />}

        {!enabled ? (
          <section className="empty-state" role="status">
            {IS_PRIMARY_SITE ? <h1 className="text-2xl font-semibold text-[color:var(--ink)]">AI 服务暂未开放</h1> : <h2 className="text-2xl font-semibold text-[color:var(--ink)]">中转站专区暂未开放</h2>}
            <p className="mt-3 text-sm leading-6">运营者已暂时关闭该专区。可以先浏览报价目录中的“中转 / 反代”形态商品。</p>
            <Link href="/products?comparable=false&delivery_type=relay_api" className="button-primary mt-6">查看中转类报价</Link>
          </section>
        ) : !relays ? (
          <RelayRetryFallback advertiseEnabled={Boolean(meta?.advertise_enabled)} />
        ) : stations.length === 0 ? (
          <section className="empty-state" role="status">
            {IS_PRIMARY_SITE ? <h1 className="text-2xl font-semibold text-[color:var(--ink)]">还没有收录 AI 服务</h1> : <h2 className="text-2xl font-semibold text-[color:var(--ink)]">还没有收录中转站</h2>}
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
            <RelayDirectory stations={stations} initialView={view} initialNow={initialNow}
              sponsor={sglbl} revision={snapshot?.revision} stale={stale} />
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
