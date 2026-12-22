import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { BRAND } from "@/lib/brands";
import { SITE_URL } from "@/lib/site";
import { getArticles } from "@/lib/site-content";
import { getWeeklyReports } from "@/lib/api";
import { BrandArticleIndex } from "@/components/brand-content";

export const dynamic = "force-dynamic";
type Props = { searchParams: Promise<{ page?: string }> };
function pageNumber(raw?: string) { return raw && /^[1-9]\d{0,5}$/.test(raw) ? Number(raw) : 1; }
export async function generateMetadata({ searchParams }: Props): Promise<Metadata> {
  const rawPage = (await searchParams).page;
  const page = pageNumber(rawPage);
  const isPaginatedVariant = rawPage !== undefined || page > 1;
  const hasArticles = isPaginatedVariant
    ? false
    : await getArticles(1).then((result) => result.total > 0).catch(() => false);

  let robots: Metadata["robots"];
  if (isPaginatedVariant) {
    robots = { index: false, follow: true };
  } else if (!hasArticles) {
    robots = { index: true, follow: true, googleBot: { index: false, follow: true } };
  }

  return {
    title: "文章与价格周报",
    description: `阅读 ${BRAND.name} 发布的 AI 订阅选购文章、产品使用观察与每周价格周报，跟踪主流 AI 会员主最低价涨跌、新收录店铺及中转站可用率变化。`,
    alternates: { canonical: `${SITE_URL}/articles` },
    ...(robots ? { robots } : {}),
  };
}
export default async function ArticlesPage({ searchParams }: Props) {
  const page = pageNumber((await searchParams).page);
  const [result, reports] = await Promise.all([
    getArticles(page),
    page === 1 ? getWeeklyReports().catch(() => []) : Promise.resolve([]),
  ]);
  if (page > 1 && !result.items.length) notFound();
  return <BrandArticleIndex articles={result.items} reports={reports}>
    <nav className="article-pagination" aria-label="文章分页">{page > 1 && <Link href={page > 2 ? `/articles?page=${page - 1}` : "/articles"}>上一页</Link>}{page * result.page_size < result.total && <Link href={`/articles?page=${page + 1}`}>下一页</Link>}</nav>
  </BrandArticleIndex>;
}
