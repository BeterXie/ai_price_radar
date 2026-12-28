import { promises as fs } from "node:fs";
import path from "node:path";
import { cache } from "react";
import type { RelayPageSnapshot } from "./types";

const MAX_BYTES = 4 * 1024 * 1024;
let cached: { file: string; mtime: number; ino: number; size: number; data: RelayPageSnapshot } | undefined;
const pending = new Map<string, Promise<RelayPageSnapshot | null>>();

async function readSnapshot(file: string): Promise<RelayPageSnapshot | null> {
  try {
    const stat = await fs.stat(file);
    if (stat.size > MAX_BYTES) return null;
    if (cached?.file === file && cached.mtime === stat.mtimeMs && cached.ino === stat.ino && cached.size === stat.size) return cached.data;
    const bytes = await fs.readFile(file);
    if (bytes.length > MAX_BYTES) return null;
    const data = JSON.parse(bytes.toString("utf8")) as RelayPageSnapshot;
    if (data?.schema_version !== "pricememo.relays.v1" || !/^[a-f0-9]{32}$/.test(data.revision) ||
        !Number.isFinite(Date.parse(data.generated_at)) || !Array.isArray(data.relays?.items) ||
        data.relays.total !== data.relays.items.length || typeof data.relays.enabled !== "boolean" ||
        !Array.isArray(data.sponsors?.items) || typeof data.sponsors.enabled !== "boolean" ||
        typeof data.advertise_enabled !== "boolean") return null;
    cached = { file, mtime: stat.mtimeMs, ino: stat.ino, size: stat.size, data };
    return data;
  } catch {
    // A deployment without a valid snapshot displays the retry UI. It never
    // turns visitor requests back into live database aggregations.
    return null;
  }
}

export const getRelaySnapshot = cache(async (): Promise<RelayPageSnapshot | null> => {
  const directory = process.env.RELAY_SNAPSHOT_DIR || path.join(process.cwd(), "public", "relay-snapshots");
  const file = path.join(directory, "directory.json");
  const active = pending.get(file);
  if (active) return active;
  const request = readSnapshot(file);
  pending.set(file, request);
  try { return await request; }
  finally { pending.delete(file); }
});

export function relaySnapshotStale(snapshot: RelayPageSnapshot): boolean {
  return Date.now() - Date.parse(snapshot.generated_at) > 2 * 60 * 60 * 1000;
}
