import { getRelaySnapshot, relaySnapshotStale } from "@/lib/relay-snapshot";
import { IS_PRIMARY_SITE } from "@/lib/brands";

export const dynamic = "force-dynamic";

export async function GET() {
  if (!IS_PRIMARY_SITE) return new Response(null, { status: 404 });
  const snapshot = await getRelaySnapshot();
  return Response.json({ revision: snapshot?.revision ?? null, stale: snapshot ? relaySnapshotStale(snapshot) : null },
    { headers: { "Cache-Control": "no-store" } });
}
