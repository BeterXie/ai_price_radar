import { buildGoogleSitemapEntries, renderSitemapXml } from "@/lib/google-sitemap";

export const dynamic = "force-dynamic";

export async function GET() {
  const entries = await buildGoogleSitemapEntries();
  return new Response(renderSitemapXml(entries), {
    status: 200,
    headers: {
      "Content-Type": "application/xml; charset=utf-8",
      "Cache-Control": "public, must-revalidate, max-age=0",
    },
  });
}
