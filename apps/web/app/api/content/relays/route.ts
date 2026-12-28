import { timingSafeEqual } from "node:crypto";
import { revalidatePath } from "next/cache";

export const runtime = "nodejs";

export async function POST(request: Request) {
  const expected = process.env.CONTENT_REVALIDATE_KEY || "";
  const provided = request.headers.get("x-content-key") || "";
  if (expected.length < 32 || Buffer.byteLength(provided) !== Buffer.byteLength(expected) ||
      !timingSafeEqual(Buffer.from(provided), Buffer.from(expected))) {
    return Response.json({ error: "unauthorized" }, { status: 401 });
  }
  revalidatePath("/relays");
  return Response.json({ ok: true });
}
