import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { ArrowLeft, ArrowRight } from "@phosphor-icons/react/ssr";
import { InfoPage, SectionIntro } from "@/components/page-shell";
import { breadcrumbJsonLd, JsonLd } from "@/components/structured-data";
import { getWeeklyReport } from "@/lib/api";
import { exactTime, money } from "@/lib/format";
import { SITE_URL } from "@/lib/site";
import { ensureMetaDescription } from "@/lib/seo-text";
import type { WeeklyReportPriceChange } from "@/lib/types";
import {
  changeTone,
  formatChangePercent,
  formatRate,
  parseReportWeek,
  REPORT_TITLE,
  reportDateRange,
  reportTitle,
  reportWeekLabel,
} from "@/lib/weekly-report";

export const dynamic = "force-dynamic";

type Props = { params: Promise<{ week: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { week } = await params;
  const parsed = parseReportWeek(week);
  if (!parsed) {
    return { title: "周报不存在", robots: { index: false, follow: true } };
  }
  const report = await getWeeklyReport(week);
  if (!report) {
    return { title: "周报不存在", robots: { index: false, follow: true } };
  }
  const title = reportTitle(report.year, report.week_number);
  const range = reportDateRange(report.starts_at, report.ends_at);
  const supplement = `${title}（${range}）汇总主流 AI 订阅商品主最低价涨跌、新收录与停更店铺动态及中转站可用率统计。`;
  const description = ensureMetaDescription(report.headline, supplement, supplement);
  const canonical = `/reports/${encodeURIComponent(report.week)}`;
  return {
    title,
    description,
    alternates: { canonical },
    openGraph: {
      title: `${title} · AI Price Memory`,
      description,
      url: canonical,
      type: "article",
      publishedTime: report.ends_at,
      modifiedTime: report.generated_at,
    },
  };
}

const TONE_BADGE_CLASSES: Record<ReturnType<typeof changeTone>, string> = {
  down: "status-pill status-success",
  up: "status-pill status-danger",
  flat: "status-pill",
  none: "status-pill",
};

function ChangeBadge({ value }: { value: number | null }) {
  const tone = changeTone(value);
  return <span className={`${TONE_BADGE_CLASSES[tone]} tabular-nums`}>{formatChangePercent(value)}</span>;
}

function MoverCard({ title, items }: { title: string; items: WeeklyReportPriceChange[] }) {
  return (
    <div className="surface-panel p-5">
      <h3 className="text-sm font-semibold">{title}</h3>
      {items.length ? (
        <ul className="mt-3 divide-y divide-[color:var(--line)]">
          {items.map((item) => (
            <li key={item.slug} className="flex items-center justify-between gap-3 py-2.5 first:pt-0 last:pb-0">
              <div className="min-w-0">
                <Link
                  prefetch={false}
                  href={`/products/${encodeURIComponent(item.slug)}`}
                  className="block truncate text-sm font-medium hover:underline underline-offset-4"
                >
                  {item.display_name}
                </Link>
                <p className="mt-0.5 text-xs tabular-nums text-[color:var(--muted)]">
                  {money(item.previous_trusted_lowest_price, item.price_currency)} →{" "}
                  {money(item.trusted_lowest_price, item.price_currency)}
                </p>
              </div>
              <ChangeBadge value={item.change_percent} />
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-3 text-xs text-[color:var(--muted)]">本周无明显变动。</p>
      )}
    </div>
  );
}

export default async function WeeklyReportDetailPage({ params }: Props) {
  const { week } = await params;
  if (!parseReportWeek(week)) notFound();
  const report = await getWeeklyReport(week);
  if (!report) notFound();

  const title = reportTitle(report.year, report.week_number);
  const range = reportDateRange(report.starts_at, report.ends_at);
  const canonical = `${SITE_URL}/reports/${encodeURIComponent(report.week)}`;
  const structuredData = [
    breadcrumbJsonLd([
      { name: "首页", path: "/" },
      { name: REPORT_TITLE, path: "/reports" },
      { name: reportWeekLabel(report.year, report.week_number), path: `/reports/${encodeURIComponent(report.week)}` },
    ]),
    {
      "@context": "https://schema.org",
      "@type": "Article",
      "@id": `${canonical}#article`,
      headline: title,
      description: report.headline || `${title}（${range}）市场价格与可用率周报。`,
      datePublished: report.ends_at,
      dateModified: report.generated_at,
      inLanguage: "zh-CN",
      mainEntityOfPage: canonical,
      publisher: { "@id": `${SITE_URL}/#organization` },
      author: { "@id": `${SITE_URL}/#organization` },
    },
  ];

  return (
    <InfoPage
      eyebrow={`价格周报 · ${range}`}
      title={title}
      description={report.headline || undefined}
      meta={
        <>
          <span>统计口径：北京时间自然周</span>
          <span>币种：{report.price_currency}</span>
          <span>生成于：{exactTime(report.generated_at)}</span>
          <Link href="/reports" className="font-medium text-[color:var(--ink)] underline underline-offset-4">
            全部周报
          </Link>
        </>
      }
    >
      <JsonLd data={structuredData} />

      <dl className="data-strip grid-cols-2 lg:grid-cols-4">
        <div className="data-cell">
          <dt className="data-label">统计商品</dt>
          <dd className="data-value">{report.products.length} 项</dd>
        </div>
        <div className="data-cell">
          <dt className="data-label">新收录店铺</dt>
          <dd className="data-value">{report.new_shops.count} 家</dd>
        </div>
        <div className="data-cell">
          <dt className="data-label">暂停更新店铺</dt>
          <dd className="data-value">{report.stopped_shops.count} 家</dd>
        </div>
        <div className="data-cell">
          <dt className="data-label">已处理纠错</dt>
          <dd className="data-value">{report.corrections_resolved} 条</dd>
        </div>
      </dl>

      {(report.drops.length > 0 || report.rises.length > 0) && (
        <section className="mt-10" aria-labelledby="weekly-movers">
          <SectionIntro title="本周涨跌焦点" />
          <div id="weekly-movers" className="mt-4 grid gap-4 md:grid-cols-2">
            <MoverCard title="降幅最大" items={report.drops} />
            <MoverCard title="涨幅最大" items={report.rises} />
          </div>
        </section>
      )}

      {report.products.length > 0 && (
        <section className="mt-12" aria-labelledby="weekly-products">
          <SectionIntro
            title="主流商品周度报价"
            description="对比本周末与上周末的可信有货最低观测价（仅统计人民币可比报价）。"
          />
          <div id="weekly-products" className="mt-4 overflow-x-auto rounded-[9px] border border-[color:var(--line-strong)] bg-[color:var(--panel)]">
            <table className="w-full min-w-[560px] border-collapse text-left text-sm">
              <thead>
                <tr className="border-b border-[color:var(--line-strong)] text-xs text-[color:var(--muted)]">
                  <th className="px-4 py-3 font-semibold">商品</th>
                  <th className="px-4 py-3 font-semibold">品牌</th>
                  <th className="px-4 py-3 text-right font-semibold">上周末</th>
                  <th className="px-4 py-3 text-right font-semibold">本周末</th>
                  <th className="px-4 py-3 text-right font-semibold">周变动</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[color:var(--line)]">
                {report.products.map((item) => (
                  <tr key={item.slug}>
                    <td className="px-4 py-3 font-medium">
                      <Link
                        prefetch={false}
                        href={`/products/${encodeURIComponent(item.slug)}`}
                        className="hover:underline underline-offset-4"
                      >
                        {item.display_name}
                      </Link>
                    </td>
                    <td className="px-4 py-3 text-[color:var(--muted)]">{item.brand}</td>
                    <td className="px-4 py-3 text-right tabular-nums text-[color:var(--muted)]">
                      {money(item.previous_trusted_lowest_price, item.price_currency)}
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums font-medium">
                      {money(item.trusted_lowest_price, item.price_currency)}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <ChangeBadge value={item.change_percent} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <section className="mt-12 grid gap-4 md:grid-cols-2" aria-label="店铺动态">
        <div className="surface-panel p-5">
          <h2 className="text-sm font-semibold">本周新收录店铺（{report.new_shops.count}）</h2>
          {report.new_shops.items.length ? (
            <div className="mt-3 flex flex-wrap gap-2">
              {report.new_shops.items.map((shop) => (
                <Link
                  key={shop.token}
                  prefetch={false}
                  href={`/shops/${encodeURIComponent(shop.token)}`}
                  className="rounded-full border border-[color:var(--line-strong)] px-3 py-1 text-xs hover:border-[color:var(--ink)] transition-colors"
                >
                  {shop.name}
                </Link>
              ))}
            </div>
          ) : (
            <p className="mt-2 text-xs text-[color:var(--muted)]">本周暂无新收录的公开店铺。</p>
          )}
        </div>
        <div className="surface-panel p-5">
          <h2 className="text-sm font-semibold">暂停更新店铺（{report.stopped_shops.count}）</h2>
          {report.stopped_shops.items.length ? (
            <div className="mt-3 flex flex-wrap gap-2">
              {report.stopped_shops.items.map((shop) => (
                <Link
                  key={shop.token}
                  prefetch={false}
                  href={`/shops/${encodeURIComponent(shop.token)}`}
                  className="rounded-full border border-[color:var(--line-strong)] px-3 py-1 text-xs text-[color:var(--muted)] hover:border-[color:var(--ink)] hover:text-[color:var(--ink)] transition-colors"
                >
                  {shop.name}
                </Link>
              ))}
            </div>
          ) : (
            <p className="mt-2 text-xs text-[color:var(--muted)]">无连续 7 天以上未成功更新的店铺。</p>
          )}
        </div>
      </section>

      {report.relays && report.relays.length > 0 && (
        <section className="mt-12" aria-labelledby="weekly-relays">
          <SectionIntro
            title="中转站周度探活统计"
            description="仅统计该周在 30 天探活保留窗口内的公开中转站。"
          />
          {(() => {
            const showLegacyCandy = report.relays.some((station) => station.candy_sample_count > 0);
            return (
              <div id="weekly-relays" className="mt-4 overflow-x-auto rounded-[9px] border border-[color:var(--line-strong)] bg-[color:var(--panel)]">
                <table className="w-full min-w-[480px] border-collapse text-left text-sm">
                  <thead>
                    <tr className="border-b border-[color:var(--line-strong)] text-xs text-[color:var(--muted)]">
                      <th className="px-4 py-3 font-semibold">中转站</th>
                      <th className="px-4 py-3 text-right font-semibold">有效探活</th>
                      <th className="px-4 py-3 text-right font-semibold">可用率</th>
                      {showLegacyCandy ? <th className="px-4 py-3 text-right font-semibold">糖果题通过率</th> : null}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[color:var(--line)]">
                    {report.relays.map((station) => (
                      <tr key={station.id}>
                        <td className="px-4 py-3 font-medium">
                          <Link prefetch={false} href={`/relays#relay-${station.id}`} className="hover:underline underline-offset-4">
                            {station.name}
                          </Link>
                        </td>
                        <td className="px-4 py-3 text-right tabular-nums text-[color:var(--muted)]">
                          {station.sample_count} 次
                        </td>
                        <td className="px-4 py-3 text-right tabular-nums font-medium">
                          {formatRate(station.success_rate)}
                        </td>
                        {showLegacyCandy ? (
                          <td className="px-4 py-3 text-right tabular-nums text-[color:var(--muted)]">
                            {station.candy_sample_count > 0
                              ? `${formatRate(station.candy_pass_rate)}（${station.candy_sample_count}）`
                              : "—"}
                          </td>
                        ) : null}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            );
          })()}
        </section>
      )}

      <nav
        aria-label="周报翻页"
        className="mt-12 flex flex-wrap items-center justify-between gap-4 border-t border-[color:var(--line)] pt-6 text-sm"
      >
        {report.previous_week ? (
          <Link
            href={`/reports/${encodeURIComponent(report.previous_week)}`}
            className="inline-flex items-center gap-1.5 font-medium hover:underline underline-offset-4"
          >
            <ArrowLeft size={15} aria-hidden="true" /> 上一周（{report.previous_week}）
          </Link>
        ) : (
          <span className="text-[color:var(--muted)]">已是较早一期</span>
        )}
        {report.next_week ? (
          <Link
            href={`/reports/${encodeURIComponent(report.next_week)}`}
            className="inline-flex items-center gap-1.5 font-medium hover:underline underline-offset-4"
          >
            下一周（{report.next_week}） <ArrowRight size={15} aria-hidden="true" />
          </Link>
        ) : (
          <span className="text-[color:var(--muted)]">已是最新一期</span>
        )}
      </nav>
    </InfoPage>
  );
}
