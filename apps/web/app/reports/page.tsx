import type { Metadata } from "next";
import Link from "next/link";
import { ArrowRight } from "@phosphor-icons/react/ssr";
import { InfoPage } from "@/components/page-shell";
import { breadcrumbJsonLd, JsonLd } from "@/components/structured-data";
import { getWeeklyReports } from "@/lib/api";
import { PRODUCTS_PATH } from "@/lib/catalog";
import { SITE_URL } from "@/lib/site";
import type { WeeklyReportSummary } from "@/lib/types";
import { REPORT_TITLE, REPORTS_PATH, reportDateRange, reportPath, reportWeekLabel } from "@/lib/weekly-report";

export const dynamic = "force-dynamic";

const description = "每周基于历史观测数据自动生成，汇总主流 AI 订阅商品主最低价涨跌、新收录与停更店铺、中转站可用率及公开纠错处理。";

export const metadata: Metadata = {
  title: REPORT_TITLE,
  description,
  alternates: { canonical: REPORTS_PATH },
  openGraph: {
    title: `${REPORT_TITLE} · AI Price Memory`,
    description,
    url: REPORTS_PATH,
    type: "website",
  },
};

function renderReportsBody(reports: WeeklyReportSummary[], loadFailed: boolean) {
  if (loadFailed) {
    return (
      <div className="surface-panel p-6 text-sm text-[color:var(--muted)]" role="alert">
        <p className="font-medium text-[color:var(--ink)]">价格周报暂时无法加载。</p>
        <p className="mt-2">请稍后刷新重试，或先查看当前报价目录。</p>
        <div className="mt-4 flex flex-wrap gap-4">
          <a href={REPORTS_PATH} className="font-medium text-[color:var(--ink)] underline underline-offset-4">
            重新加载
          </a>
          <Link href={PRODUCTS_PATH} className="font-medium text-[color:var(--ink)] underline underline-offset-4">
            查看当前报价目录
          </Link>
        </div>
      </div>
    );
  }
  if (!reports.length) {
    return (
      <div className="surface-panel p-6 text-sm text-[color:var(--muted)]">
        <p>暂无已完成周期的价格周报。</p>
        <p className="mt-3">
          <Link href={PRODUCTS_PATH} className="font-medium text-[color:var(--ink)] underline underline-offset-4">
            查看当前报价目录
          </Link>
        </p>
      </div>
    );
  }
  return (
    <ul className="grid gap-4 sm:grid-cols-2">
      {reports.map((report) => (
        <li key={report.week} className="surface-panel flex flex-col justify-between gap-4 p-5">
          <div>
            <p className="text-xs font-medium text-[color:var(--muted)]">
              <span>{reportWeekLabel(report.year, report.week_number)}</span>
              <span className="mx-1.5">·</span>
              <span>{reportDateRange(report.starts_at, report.ends_at)}</span>
            </p>
            <h2 className="mt-2 text-lg font-semibold leading-snug tracking-[-.02em]">
              <Link href={reportPath(report.week)} className="hover:underline underline-offset-4">
                {REPORT_TITLE} {reportWeekLabel(report.year, report.week_number)}
              </Link>
            </h2>
            {report.headline ? (
              <p className="mt-2 text-sm leading-6 text-[color:var(--muted)]">{report.headline}</p>
            ) : null}
          </div>
          <Link
            href={reportPath(report.week)}
            className="inline-flex items-center gap-1.5 text-sm font-medium text-[color:var(--ink)] hover:underline underline-offset-4"
          >
            阅读周报 <ArrowRight size={15} aria-hidden="true" />
          </Link>
        </li>
      ))}
    </ul>
  );
}

export default async function ReportsIndexPage() {
  let loadFailed = false;
  const reports = await getWeeklyReports().catch(() => {
    loadFailed = true;
    return [];
  });
  const structuredData = [
    breadcrumbJsonLd([
      { name: "首页", path: "/" },
      { name: REPORT_TITLE, path: REPORTS_PATH },
    ]),
    ...(reports.length
      ? [
          {
            "@context": "https://schema.org",
            "@type": "ItemList",
            name: REPORT_TITLE,
            numberOfItems: reports.length,
            itemListElement: reports.map((item, index) => ({
              "@type": "ListItem",
              position: index + 1,
              name: `${REPORT_TITLE} ${reportWeekLabel(item.year, item.week_number)}`,
              url: `${SITE_URL}${reportPath(item.week)}`,
            })),
          },
        ]
      : []),
  ];

  return (
    <InfoPage
      eyebrow="价格周报"
      title={REPORT_TITLE}
      description="按自然周（北京时间周一至周日）自动汇总主流 AI 订阅报价变动、店铺动态与中转站探活记录。"
    >
      <JsonLd data={structuredData} />
      {renderReportsBody(reports, loadFailed)}
    </InfoPage>
  );
}
