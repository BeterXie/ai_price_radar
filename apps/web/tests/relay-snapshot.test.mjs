import assert from "node:assert/strict";
import { promises as fs } from "node:fs";
import test from "node:test";
import { getRelaySnapshot, relaySnapshotStale } from "../lib/relay-snapshot.ts";
import { GET as snapshotVersion } from "../app/relays/version/route.ts";

test("relay snapshots coalesce reads, detect atomic replacements and recover without querying the API", async (context) => {
  let ino = 1, reads = 0, missing = false, oversized = false, malformed = false;
  const data = {
    schema_version: "pricememo.relays.v1", revision: "a".repeat(32), generated_at: "2026-12-28T00:00:00Z",
    relays: { enabled: true, items: [], total: 0 }, sponsors: { enabled: true, items: [] }, advertise_enabled: false,
  };
  context.mock.method(globalThis, "fetch", () => { throw new Error("Snapshot reads must never call the API"); });
  context.mock.method(fs, "stat", async () => {
    if (missing) throw new Error("ENOENT");
    return { size: oversized ? 5 * 1024 * 1024 : 300, mtimeMs: 100, ino };
  });
  context.mock.method(fs, "readFile", async () => {
    reads++;
    return Buffer.from(malformed ? "{" : JSON.stringify(data));
  });
  const batch = await Promise.all(Array.from({ length: 100 }, () => getRelaySnapshot()));
  assert.equal(reads, 1);
  assert.ok(batch.every(item => item === batch[0]));
  assert.deepEqual(batch[0], data);
  assert.equal(await getRelaySnapshot(), batch[0]);
  assert.equal(reads, 1);

  // Same size and mtime, but a new inode after the publisher's atomic replace.
  ino++;
  data.revision = "b".repeat(32);
  data.relays.enabled = false;
  assert.equal((await getRelaySnapshot()).relays.enabled, false);
  assert.equal(reads, 2);

  for (const invalid of ["schema", "revision", "timestamp", "total", "toggle"]) {
    const saved = structuredClone(data);
    if (invalid === "schema") data.schema_version = "unknown";
    if (invalid === "revision") data.revision = "bad";
    if (invalid === "timestamp") data.generated_at = "bad";
    if (invalid === "total") data.relays.total = 1;
    if (invalid === "toggle") data.sponsors.enabled = "false";
    ino++;
    assert.equal(await getRelaySnapshot(), null, invalid);
    Object.assign(data, saved);
  }
  malformed = true;
  ino++;
  assert.equal(await getRelaySnapshot(), null);
  malformed = false;
  missing = true;
  assert.equal(await getRelaySnapshot(), null);
  missing = false;
  oversized = true;
  const before = reads;
  assert.equal(await getRelaySnapshot(), null);
  assert.equal(reads, before);
  oversized = false;
  assert.deepEqual(await getRelaySnapshot(), data);

  context.mock.method(Date, "now", () => Date.parse(data.generated_at) + 3 * 60 * 60 * 1000);
  assert.equal(relaySnapshotStale(data), true);
  assert.equal(relaySnapshotStale({ ...data, generated_at: new Date(Date.now()).toISOString() }), false);
  const overdue = await snapshotVersion();
  assert.equal(overdue.headers.get("cache-control"), "no-store");
  assert.deepEqual(await overdue.json(), { revision: data.revision, stale: true });
  // Publication recovers without changing the business revision. Clients still
  // receive a freshness transition so their warning and health state can recover.
  const recoveredAt = Date.now();
  context.mock.method(Date, "now", () => recoveredAt);
  data.generated_at = new Date(recoveredAt).toISOString();
  ino++;
  assert.deepEqual(await (await snapshotVersion()).json(), { revision: data.revision, stale: false });
  missing = true;
  assert.deepEqual(await (await snapshotVersion()).json(), { revision: null, stale: null });
});
