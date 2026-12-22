import { timingSafeEqual } from "node:crypto";
import { revalidatePath, revalidateTag } from "next/cache";

export const runtime = "nodejs";

export async function POST(request: Request) {
  const expected = process.env.CONTENT_REVALIDATE_KEY || "";
  const provided = request.headers.get("x-content-key") || "";
  if (expected.length < 32 || Buffer.byteLength(provided) !== Buffer.byteLength(expected) ||
      !timingSafeEqual(Buffer.from(provided), Buffer.from(expected))) {
    return Response.json({ error: "unauthorized" }, { status: 401 });
  }
  const body = await request.text();
  if (body.length > 32768) return Response.json({ error: "too large" }, { status: 413 });
  let slugs: unknown;
  try { slugs = JSON.parse(body).slugs; } catch { return Response.json({ error: "invalid JSON" }, { status: 400 }); }
  if (!Array.isArray(slugs) || slugs.length < 1 || slugs.length > 100 ||
      slugs.some((slug) => typeof slug !== "string" || slug.length > 160 || !/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(slug))) {
    return Response.json({ error: "invalid slugs" }, { status: 400 });
  }
  for (const slug of new Set(slugs as string[])) {
    revalidateTag(`skill:${slug}`, { expire: 0 });
    revalidatePath(`/skills/${slug}`);
  }
  revalidatePath("/skills");
  revalidatePath("/tools");
  revalidatePath("/tools/skills");
  revalidatePath("/sitemap.xml");
  revalidatePath("/sitemap-google.xml");
  return Response.json({ ok: true });
}
