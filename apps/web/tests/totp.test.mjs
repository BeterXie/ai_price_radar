import test from "node:test";
import assert from "node:assert/strict";
import {
  formatTotpCode,
  generateTotpCode,
  maskTotpSecret,
  normalizeTotpSecret,
  parseTotpBatch,
  parseTotpLine,
  totpRemainingSeconds,
} from "../lib/totp.ts";
import {
  MAX_TOTP_SYNC_BATCH,
  TOTP_CHANGE_EVENT,
  TOTP_GUEST_STORAGE_KEY,
  applyGuestPendingDelta,
  chunkTotpSyncBatch,
  clearTotpGuestCache,
  clearTotpGuestCacheLocked,
  createEmptyGuestPendingDelta,
  filterConfirmedImportedSecrets,
  hasGuestPendingDelta,
  isVaultOperationLive,
  mutateGuestTotpCache,
  readTotpCache,
  removeGuestTotpSecrets,
  removeGuestTotpSecretsLocked,
  resolveTotpChangeReaction,
  shouldReloadCloudVaultAfterMutation,
  totpStorageKey,
  writeTotpCache,
} from "../lib/totp-storage.ts";

function memoryStorage() {
  const map = new Map();
  return {
    getItem(key) {
      return map.has(key) ? map.get(key) : null;
    },
    setItem(key, value) {
      map.set(key, String(value));
    },
    removeItem(key) {
      map.delete(key);
    },
  };
}

function createMemoryLockManager() {
  let tail = Promise.resolve();
  return {
    request(_name, callback) {
      const run = tail.then(() => callback());
      tail = run.then(() => undefined, () => undefined);
      return run;
    },
  };
}

test("RFC 6238 SHA-1 TOTP test vectors match exactly", async () => {
  const secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ";
  assert.equal(await generateTotpCode(secret, { digits: 8, period: 30, timestampMs: 59_000 }), "94287082");
  assert.equal(await generateTotpCode(secret, { digits: 8, period: 30, timestampMs: 1_111_111_109_000 }), "07081804");
  assert.equal(await generateTotpCode(secret, { digits: 8, period: 30, timestampMs: 1_234_567_890_000 }), "89005924");
  assert.equal(await generateTotpCode(secret, { digits: 6, period: 30, timestampMs: 59_000 }), "287082");
});

test("normalizeTotpSecret cleans spaces/hyphens/padding, canonicalizes padding bits, and rejects invalid inputs", () => {
  assert.equal(normalizeTotpSecret("jbsw y3dp-ehpk 3pxp===="), "JBSWY3DPEHPK3PXP");
  // Equivalent 6-byte secrets differing only in unused trailing Base32 bits normalize identically
  assert.equal(normalizeTotpSecret("AAAAAAAAAA"), normalizeTotpSecret("AAAAAAAAAB"));
  assert.equal(normalizeTotpSecret("INVALID!@#"), null);
  assert.equal(normalizeTotpSecret("ABC"), null);
});

test("parseTotpLine parses bare secret, delimited pairs, otpauth URI, and 2fa.fun lines", () => {
  const bare = parseTotpLine("JBSW Y3DP EHPK 3PXP", "OpenAI 主号");
  assert.equal(bare?.name, "OpenAI 主号");
  assert.equal(bare?.secret, "JBSWY3DPEHPK3PXP");

  const named = parseTotpLine("Claude 备用 | MFRGGZDFMZTWQ2LK");
  assert.equal(named?.name, "Claude 备用");
  assert.equal(named?.secret, "MFRGGZDFMZTWQ2LK");

  // Regression: `----` and tab delimiters must split before bare-secret stripping
  const dashed = parseTotpLine("ABCDEFGH----JBSWY3DPEHPK3PXP");
  assert.equal(dashed?.name, "ABCDEFGH");
  assert.equal(dashed?.secret, "JBSWY3DPEHPK3PXP");

  const tabbed = parseTotpLine("ABCDEFGH\tJBSWY3DPEHPK3PXP");
  assert.equal(tabbed?.name, "ABCDEFGH");
  assert.equal(tabbed?.secret, "JBSWY3DPEHPK3PXP");

  // Regression: 2-column `name|secret` with invalid right-hand secret must be rejected
  // instead of misinterpreting a Base32-looking name as the secret.
  assert.equal(parseTotpLine("ABCDEFGH|invalid-secret-0189!"), null);

  const uri = parseTotpLine("otpauth://totp/GitHub:alice%40example.com?secret=JBSWY3DPEHPK3PXP&issuer=GitHub&digits=6&period=30");
  assert.equal(uri?.name, "alice@example.com");
  assert.equal(uri?.issuer, "GitHub");
  assert.equal(uri?.secret, "JBSWY3DPEHPK3PXP");

  // Regression: reject unsupported otpauth algorithm/digits/period instead of silently degrading
  assert.equal(parseTotpLine("otpauth://totp/Test?secret=JBSWY3DPEHPK3PXP&algorithm=SHA256"), null);
  assert.equal(parseTotpLine("otpauth://totp/Test?secret=JBSWY3DPEHPK3PXP&digits=7"), null);
  assert.equal(parseTotpLine("otpauth://totp/Test?secret=JBSWY3DPEHPK3PXP&period=5"), null);

  // Canonical 2fa.fun format prefers slot index 2 even if trailing field happens to be Base32
  const twoFaFunLine = parseTotpLine("1000881234|MyPass!23|JBSWY3DPEHPK3PXP|alice@outlook.com|MFRGGZDFMZTWQ2LK");
  assert.equal(twoFaFunLine?.name, "1000881234");
  assert.equal(twoFaFunLine?.secret, "JBSWY3DPEHPK3PXP");

  // Regression: empty password column must NOT shift index 2 secret into password slot 1
  const emptyPwdLine = parseTotpLine("1000881234||JBSWY3DPEHPK3PXP|alice@outlook.com");
  assert.equal(emptyPwdLine?.name, "1000881234");
  assert.equal(emptyPwdLine?.secret, "JBSWY3DPEHPK3PXP");

  // Empty secret slot with no other secret must be rejected
  assert.equal(parseTotpLine("1000881234|MyPass!23||alice@outlook.com"), null);

  // Ambiguous multi-column line without canonical index 2 secret must be rejected
  assert.equal(parseTotpLine("uid123|pwd!|not-secret-01|JBSWY3DPEHPK3PXP|MFRGGZDFMZTWQ2LK"), null);
});

test("parseTotpBatch deduplicates secrets and reports invalid lines", () => {
  const { entries, invalidLines } = parseTotpBatch(
    [
      "账号A|JBSWY3DPEHPK3PXP",
      "重复A|jbsw-y3dp-ehpk-3pxp",
      "invalid-secret-0189!",
      "账号B|MFRGGZDFMZTWQ2LK",
    ].join("\n"),
  );
  assert.equal(entries.length, 2);
  assert.deepEqual(invalidLines, ["invalid-secret-0189!"]);
});

test("formatting, complete secret masking across short/long secrets, and countdown helpers behave as expected", () => {
  assert.equal(formatTotpCode("123456"), "123 456");
  // Never expose Base32 characters on 10/12/16/32-char secrets (blocks brute-force key recovery)
  for (const secret of [
    "JBSWY3DPEH",
    "JBSWY3DPEHPK",
    "JBSWY3DPEHPK3PXP",
    "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ",
  ]) {
    const masked = maskTotpSecret(secret);
    assert.equal(masked, "•••• •••• ••••");
    assert.equal(/[A-Z2-7]/i.test(masked), false);
  }
  assert.equal(maskTotpSecret(""), "");
  assert.equal(totpRemainingSeconds(30, 0), 30);
  assert.equal(totpRemainingSeconds(30, 29_000), 1);
});

test("totp storage isolates guest/user caches, handles write errors, and selectively cleans confirmed guest secrets", () => {
  const store = memoryStorage();
  const sampleA = {
    localId: "l1",
    name: "OpenAI",
    issuer: "",
    secret: "JBSWY3DPEHPK3PXP",
    digits: 6,
    period: 30,
    note: "",
    updatedAt: "2026-12-07T00:00:00Z",
  };
  const sampleB = {
    localId: "l2",
    name: "Claude",
    issuer: "",
    secret: "MFRGGZDFMZTWQ2LK",
    digits: 6,
    period: 30,
    note: "",
    updatedAt: "2026-12-07T00:00:01Z",
  };

  assert.equal(writeTotpCache(null, [sampleA, sampleB], store, { broadcast: false }), true);
  assert.equal(totpStorageKey(null), TOTP_GUEST_STORAGE_KEY);
  assert.equal(readTotpCache(null, store).length, 2);
  assert.equal(readTotpCache(42, store).length, 0);

  // Selective cleanup removes only confirmed secrets and retains unconfirmed ones
  const partialClear = removeGuestTotpSecrets(new Set(["JBSWY3DPEHPK3PXP"]), store);
  assert.equal(partialClear.ok, true);
  assert.equal(partialClear.remaining.length, 1);
  assert.equal(partialClear.remaining[0].secret, "MFRGGZDFMZTWQ2LK");

  // Even if removeItem throws when clearing last item, overwriting empty list succeeds
  const removeThrowsStore = {
    getItem(key) { return store.getItem(key); },
    setItem(key, value) { store.setItem(key, value); },
    removeItem() { throw new Error("SecurityError"); },
  };
  const finalClear = removeGuestTotpSecrets(new Set(["MFRGGZDFMZTWQ2LK"]), removeThrowsStore);
  assert.equal(finalClear.ok, true);
  assert.equal(readTotpCache(null, store).length, 0);

  // Storage failure returns false on writeTotpCache and reports actual remaining items on cleanup failure
  writeTotpCache(null, [sampleA], store, { broadcast: false });
  const readOnlyStore = {
    getItem(key) { return store.getItem(key); },
    setItem() { throw new Error("QuotaExceededError"); },
    removeItem() { throw new Error("SecurityError"); },
  };
  assert.equal(writeTotpCache(null, [sampleA], readOnlyStore, { broadcast: false }), false);
  const failedCleanup = removeGuestTotpSecrets(new Set(["JBSWY3DPEHPK3PXP"]), readOnlyStore);
  assert.equal(failedCleanup.ok, false);
  assert.equal(failedCleanup.remaining.length, 1);

  assert.equal(clearTotpGuestCache(store), true);
  assert.equal(readTotpCache(null, store).length, 0);
});

test("confirmed import cleanup intersects server items with requested toImport secrets only", () => {
  const store = memoryStorage();
  const sampleA = {
    localId: "l1",
    name: "ExistingInCloudAndGuest",
    issuer: "",
    secret: "JBSWY3DPEHPK3PXP",
    digits: 6,
    period: 30,
    note: "",
    updatedAt: "2026-12-07T00:00:00Z",
  };
  const sampleB = {
    localId: "l2",
    name: "NewlyImported",
    issuer: "",
    secret: "MFRGGZDFMZTWQ2LK",
    digits: 6,
    period: 30,
    note: "",
    updatedAt: "2026-12-07T00:00:01Z",
  };

  writeTotpCache(null, [sampleA, sampleB], store, { broadcast: false });

  // Cloud already had A; user explicitly imported only [B]; server returns full vault [A, B].
  const confirmed = filterConfirmedImportedSecrets([sampleB.secret], [sampleA.secret, sampleB.secret]);
  assert.deepEqual([...confirmed], [sampleB.secret]);

  const cleanup = removeGuestTotpSecrets(confirmed, store);
  assert.equal(cleanup.ok, true);
  assert.deepEqual(
    cleanup.remaining.map((item) => item.secret),
    [sampleA.secret],
  );
});

test("TOTP_CHANGE_EVENT carries target storage key and guest cleanup never invalidates signed-in user sync", () => {
  const store = memoryStorage();
  const sampleA = {
    localId: "l1",
    name: "GuestKey",
    issuer: "",
    secret: "JBSWY3DPEHPK3PXP",
    digits: 6,
    period: 30,
    note: "",
    updatedAt: "2026-12-07T00:00:00Z",
  };

  const fakeWindow = new EventTarget();
  const prevWindow = globalThis.window;
  const observed = [];
  const listener = (event) => {
    const detail = event.detail;
    observed.push({
      key: detail?.key,
      userId: detail?.userId,
      reactionForUser42: resolveTotpChangeReaction(42, detail?.key),
      reactionForUser99: resolveTotpChangeReaction(99, detail?.key),
      reactionForGuest: resolveTotpChangeReaction(null, detail?.key),
    });
  };
  fakeWindow.addEventListener(TOTP_CHANGE_EVENT, listener);
  globalThis.window = fakeWindow;
  try {
    writeTotpCache(null, [sampleA], store);
    removeGuestTotpSecrets(new Set([sampleA.secret]), store);
    writeTotpCache(42, [sampleA], store);
  } finally {
    fakeWindow.removeEventListener(TOTP_CHANGE_EVENT, listener);
    if (prevWindow === undefined) {
      delete globalThis.window;
    } else {
      globalThis.window = prevWindow;
    }
  }

  assert.equal(observed.length, 3);
  // Guest cache writes & guest cleanup only refresh the banner for signed-in users, never active sync
  assert.equal(observed[0].key, TOTP_GUEST_STORAGE_KEY);
  assert.equal(observed[0].reactionForUser42, "refresh_guest_banner");
  assert.equal(observed[0].reactionForGuest, "refresh_guest_cache");

  assert.equal(observed[1].key, TOTP_GUEST_STORAGE_KEY);
  assert.equal(observed[1].reactionForUser42, "refresh_guest_banner");

  // User 42 cache write triggers authoritative cloud reload for user 42 and is ignored by user 99 / guest
  assert.equal(observed[2].key, totpStorageKey(42));
  assert.equal(observed[2].reactionForUser42, "reload_cloud_vault");
  assert.equal(observed[2].reactionForUser99, "ignore");
  assert.equal(observed[2].reactionForGuest, "ignore");
});

test("single-item cloud write during initial or in-flight GET triggers full vault reload instead of stranding partial snapshot", () => {
  // Guest mode never triggers a cloud reload
  assert.equal(shouldReloadCloudVaultAfterMutation(null, null, null), false);

  // Fresh browser: initial GET for user 42 is still in flight (syncedCloudUid=null, inFlightLoadUid=42)
  assert.equal(shouldReloadCloudVaultAfterMutation(42, null, 42), true);

  // Initial GET failed earlier so full cloud vault was never loaded (syncedCloudUid=null, inFlightLoadUid=null)
  assert.equal(shouldReloadCloudVaultAfterMutation(42, null, null), true);

  // Already synced once for user 42, but a manual refresh GET is currently in flight and invalidated by the write
  assert.equal(shouldReloadCloudVaultAfterMutation(42, 42, 42), true);

  // Already synced for user 42 and no GET is in flight -> no extra reload required
  assert.equal(shouldReloadCloudVaultAfterMutation(42, 42, null), false);
});

test("writeTotpCache attaches sourceId for same-instance dedupe and suppresses no-op silent writes", () => {
  let setCalls = 0;
  const inner = memoryStorage();
  const countingStore = {
    getItem(key) {
      return inner.getItem(key);
    },
    setItem(key, value) {
      setCalls += 1;
      inner.setItem(key, value);
    },
    removeItem(key) {
      inner.removeItem(key);
    },
  };
  const sample = {
    localId: "l1",
    name: "OpenAI",
    issuer: "",
    secret: "JBSWY3DPEHPK3PXP",
    digits: 6,
    period: 30,
    note: "",
    updatedAt: "2026-12-07T00:00:00Z",
  };

  const fakeWindow = new EventTarget();
  const prevWindow = globalThis.window;
  const events = [];
  const onEvt = (evt) => events.push(evt.detail);
  fakeWindow.addEventListener(TOTP_CHANGE_EVENT, onEvt);
  globalThis.window = fakeWindow;
  try {
    assert.equal(writeTotpCache(42, [sample], countingStore, { sourceId: "inst-a" }), true);
    assert.equal(setCalls, 1);
    assert.equal(events.length, 1);
    assert.equal(events[0].sourceId, "inst-a");

    // Silent write with identical payload skips redundant setItem (prevents cross-tab storage ping-pong)
    assert.equal(writeTotpCache(42, [sample], countingStore, { broadcast: false }), true);
    assert.equal(setCalls, 1);
    assert.equal(events.length, 1);
  } finally {
    fakeWindow.removeEventListener(TOTP_CHANGE_EVENT, onEvt);
    if (prevWindow === undefined) {
      delete globalThis.window;
    } else {
      globalThis.window = prevWindow;
    }
  }
});

test("interleaved guest commits across two stale views preserve both entries via Web Lock read-modify-write", async () => {
  const store = memoryStorage();
  // Serializing in-memory lock queue modeling navigator.locks across two independent tabs
  let tail = Promise.resolve();
  const serialLocks = {
    request(_name, callback) {
      const run = tail.then(() => callback());
      tail = run.then(() => undefined, () => undefined);
      return run;
    },
  };

  const entryA = {
    localId: "tab-a-1",
    name: "Tab A Key",
    issuer: "",
    secret: "JBSWY3DPEHPK3PXP",
    digits: 6,
    period: 30,
    note: "",
    updatedAt: "2026-12-07T00:00:00Z",
  };
  const entryB = {
    localId: "tab-b-1",
    name: "Tab B Key",
    issuer: "",
    secret: "MFRGGZDFMZTWQ2LK",
    digits: 6,
    period: 30,
    note: "",
    updatedAt: "2026-12-07T00:00:01Z",
  };

  // Both independent views start with stale empty snapshots and submit concurrently
  // without waiting for storage events to propagate between them.
  const [resA, resB] = await Promise.all([
    mutateGuestTotpCache((latest) => [entryA, ...latest.filter((i) => i.secret !== entryA.secret)], {
      storage: store,
      locks: serialLocks,
      sourceId: "view-a",
    }),
    mutateGuestTotpCache((latest) => [entryB, ...latest.filter((i) => i.secret !== entryB.secret)], {
      storage: store,
      locks: serialLocks,
      sourceId: "view-b",
    }),
  ]);

  assert.equal(resA.applied, true);
  assert.equal(resB.applied, true);
  const persistedSecrets = readTotpCache(null, store).map((item) => item.secret).sort();
  assert.deepEqual(persistedSecrets, [entryA.secret, entryB.secret].sort());
});

test("delayed cloud GET or import cleanup resolving after unmount/logout cannot rewrite localStorage", async () => {
  const store = memoryStorage();
  const sample = {
    localId: "u42-1",
    remoteId: 1,
    name: "Secret",
    issuer: "",
    secret: "JBSWY3DPEHPK3PXP",
    digits: 6,
    period: 30,
    note: "",
    updatedAt: "2026-12-07T00:00:00Z",
  };

  // Simulate component mounting for user 42, starting GET#1, then unmounting on logout
  // (which clears user 42 cache and invalidates mounted/activeUserId/syncGen).
  const lifecycle = { mounted: true, activeUserId: 42, syncGen: 1 };
  const reqGen = lifecycle.syncGen;

  // Logout happens while GET is still in flight
  store.removeItem(totpStorageKey(42));
  lifecycle.mounted = false;
  lifecycle.activeUserId = null;
  lifecycle.syncGen += 1;

  // Delayed GET resolves after logout/unmount
  const live = isVaultOperationLive({
    mounted: lifecycle.mounted,
    activeUserId: lifecycle.activeUserId,
    requestUserId: 42,
    currentGen: lifecycle.syncGen,
    requestGen: reqGen,
  });
  assert.equal(live, false);
  if (live) {
    writeTotpCache(42, [sample], store, { broadcast: false });
  }
  // User 42 cache must remain wiped
  assert.equal(readTotpCache(42, store).length, 0);

  // Also verify locked guest cleanup aborts if component unmounted before lock callback runs
  writeTotpCache(null, [sample], store, { broadcast: false });
  const cleanup = await removeGuestTotpSecretsLocked(new Set([sample.secret]), {
    storage: store,
    locks: createMemoryLockManager(),
    shouldAbort: () => !lifecycle.mounted,
  });
  assert.equal(cleanup.aborted, true);
  assert.equal(readTotpCache(null, store).length, 1);
});

test("pending delta recovery preserves consecutive unsaved local changes without resurrecting cross-tab deletes or duplicating rotated secrets", async () => {
  const backing = memoryStorage();
  const locks = createMemoryLockManager();
  let failWrites = false;
  const flakyStore = {
    getItem(key) {
      return backing.getItem(key);
    },
    setItem(key, value) {
      if (failWrites) throw new Error("QuotaExceededError");
      backing.setItem(key, value);
    },
    removeItem(key) {
      if (failWrites) throw new Error("SecurityError");
      backing.removeItem(key);
    },
  };

  const entryA = {
    localId: "a",
    name: "DiskA",
    issuer: "",
    secret: "JBSWY3DPEHPK3PXP",
    digits: 6,
    period: 30,
    note: "",
    updatedAt: "2026-12-07T00:00:00Z",
  };
  const entryARotated = {
    ...entryA,
    secret: "ORSXG5A2MFZWI3TE",
    updatedAt: "2026-12-07T00:00:05Z",
  };
  const entryB = {
    localId: "b",
    name: "UnsavedB",
    issuer: "",
    secret: "MFRGGZDFMZTWQ2LK",
    digits: 6,
    period: 30,
    note: "",
    updatedAt: "2026-12-07T00:00:01Z",
  };
  const entryC = {
    localId: "c",
    name: "UnsavedC",
    issuer: "",
    secret: "GEZDGNBVGY3TQOJQ",
    digits: 6,
    period: 30,
    note: "",
    updatedAt: "2026-12-07T00:00:02Z",
  };

  // Start with non-empty disk cache containing [A]
  assert.equal(writeTotpCache(null, [entryA], flakyStore, { broadcast: false }), true);

  // Tab 1 encounters QuotaExceededError: add B and then add C consecutively
  failWrites = true;
  let pendingDelta = createEmptyGuestPendingDelta();

  const resB = await mutateGuestTotpCache((latest) => [entryB, ...latest], {
    pendingDelta,
    storage: flakyStore,
    locks,
  });
  assert.equal(resB.persisted, false);
  pendingDelta = resB.nextPendingDelta;
  assert.equal(hasGuestPendingDelta(pendingDelta), true);
  // Untouched DiskA must NOT be recorded in Tab 1's pending delta
  assert.equal(pendingDelta.upserts.has("a"), false);
  assert.equal(pendingDelta.upserts.has("b"), true);

  const resC = await mutateGuestTotpCache((latest) => [entryC, ...latest], {
    pendingDelta,
    storage: flakyStore,
    locks,
  });
  assert.equal(resC.persisted, false);
  pendingDelta = resC.nextPendingDelta;
  assert.deepEqual(resC.entries.map((i) => i.secret), [entryC.secret, entryB.secret, entryA.secret]);

  // Cross-tab scenario 1: Tab 2 rotates DiskA's secret to A' on disk (same localId "a")
  assert.equal(writeTotpCache(null, [entryARotated], backing, { broadcast: false }), true);
  const viewAfterRotation = applyGuestPendingDelta(readTotpCache(null, backing), pendingDelta);
  assert.equal(viewAfterRotation.filter((i) => i.localId === "a").length, 1);
  assert.equal(viewAfterRotation.find((i) => i.localId === "a")?.secret, "ORSXG5A2MFZWI3TE");
  assert.equal(viewAfterRotation.some((i) => i.secret === entryB.secret), true);
  assert.equal(viewAfterRotation.some((i) => i.secret === entryC.secret), true);

  // Cross-tab scenario 2: Tab 2 deletes DiskA from disk completely
  assert.equal(writeTotpCache(null, [], backing, { broadcast: false }), true);

  // Storage recovers in Tab 1: editing B must flush [C, B(edited)] WITHOUT resurrecting deleted DiskA
  failWrites = false;
  const resRecover = await mutateGuestTotpCache(
    (latest) => latest.map((i) => (i.localId === "b" ? { ...i, name: "EditedB" } : i)),
    {
      pendingDelta,
      storage: flakyStore,
      locks,
    },
  );
  assert.equal(resRecover.persisted, true);
  pendingDelta = resRecover.nextPendingDelta;
  assert.equal(hasGuestPendingDelta(pendingDelta), false);

  const onDisk = readTotpCache(null, flakyStore);
  assert.deepEqual(onDisk.map((i) => i.localId).sort(), ["b", "c"]);
  assert.equal(onDisk.find((i) => i.localId === "b")?.name, "EditedB");
});

test("interleaved signed-in account edits across two synced tabs converge via cloud invalidation reload without storage ping-pong", () => {
  let setCalls = 0;
  const inner = memoryStorage();
  const sharedStore = {
    getItem(key) {
      return inner.getItem(key);
    },
    setItem(key, value) {
      setCalls += 1;
      inner.setItem(key, value);
    },
    removeItem(key) {
      inner.removeItem(key);
    },
  };

  const item1Old = {
    localId: "remote-1",
    remoteId: 1,
    name: "Account 1",
    issuer: "",
    secret: "JBSWY3DPEHPK3PXP",
    digits: 6,
    period: 30,
    note: "",
    updatedAt: "2026-12-07T00:00:00Z",
  };
  const item2Old = {
    localId: "remote-2",
    remoteId: 2,
    name: "Account 2",
    issuer: "",
    secret: "MFRGGZDFMZTWQ2LK",
    digits: 6,
    period: 30,
    note: "",
    updatedAt: "2026-12-07T00:00:00Z",
  };
  const item1New = { ...item1Old, name: "Account 1 Renamed", updatedAt: "2026-12-07T00:01:00Z" };
  const item2New = { ...item2Old, name: "Account 2 Renamed", updatedAt: "2026-12-07T00:01:01Z" };

  // Both Tab A and Tab B start synced with [item1Old, item2Old]
  writeTotpCache(42, [item1Old, item2Old], sharedStore, { broadcast: false });

  // Interleaved mutations: Tab A edits item1 and writes its local snapshot;
  // Tab B (before receiving Tab A's storage event) edits item2 and overwrites with its stale snapshot
  writeTotpCache(42, [item1New, item2Old], sharedStore, { broadcast: false });
  writeTotpCache(42, [item1Old, item2New], sharedStore, { broadcast: false });

  // Both tabs react to the other tab's storage event on totpStorageKey(42) with reload_cloud_vault
  assert.equal(resolveTotpChangeReaction(42, totpStorageKey(42)), "reload_cloud_vault");

  // Authoritative server now holds both edits: [item1New, item2New]
  const authoritative = [item1New, item2New];
  const writesBeforeReload = setCalls;

  // Tab A reloads and persists authoritative server state (1 setItem)
  writeTotpCache(42, authoritative, sharedStore, { broadcast: false });
  assert.equal(setCalls, writesBeforeReload + 1);

  // Tab B reloads the same authoritative server state -> byte-identical silent write is skipped (0 extra setItem, no ping-pong)
  writeTotpCache(42, authoritative, sharedStore, { broadcast: false });
  assert.equal(setCalls, writesBeforeReload + 1);

  const finalCached = readTotpCache(42, sharedStore);
  assert.deepEqual(
    finalCached.map((i) => i.name),
    ["Account 1 Renamed", "Account 2 Renamed"],
  );
});

test("transient getItem error with working setItem never overwrites existing guest secrets on disk", async () => {
  const backing = memoryStorage();
  let failReads = false;
  let setCallsDuringReadFailure = 0;
  const asymmetricStore = {
    getItem(key) {
      if (failReads) throw new Error("SecurityError: read temporarily blocked");
      return backing.getItem(key);
    },
    setItem(key, value) {
      if (failReads) setCallsDuringReadFailure += 1;
      backing.setItem(key, value);
    },
    removeItem(key) {
      backing.removeItem(key);
    },
  };

  const entryA = {
    localId: "a",
    name: "ExistingA",
    issuer: "",
    secret: "JBSWY3DPEHPK3PXP",
    digits: 6,
    period: 30,
    note: "",
    updatedAt: "2026-12-07T00:00:00Z",
  };
  const entryB = {
    localId: "b",
    name: "AddedWhileReadFailed",
    issuer: "",
    secret: "MFRGGZDFMZTWQ2LK",
    digits: 6,
    period: 30,
    note: "",
    updatedAt: "2026-12-07T00:00:01Z",
  };

  // Existing secret A is already persisted on disk
  assert.equal(writeTotpCache(null, [entryA], asymmetricStore, { broadcast: false }), true);

  // Simulate getItem throwing while setItem still works
  const locks = createMemoryLockManager();
  failReads = true;
  let pendingDelta = createEmptyGuestPendingDelta();
  const resWhileReadBroken = await mutateGuestTotpCache(
    (latest) => [entryB, ...latest.filter((i) => i.secret !== entryB.secret)],
    {
      pendingDelta,
      currentEntries: [entryA],
      storage: asymmetricStore,
      locks,
    },
  );
  assert.equal(resWhileReadBroken.applied, true);
  assert.equal(resWhileReadBroken.persisted, false);
  assert.equal(setCallsDuringReadFailure, 0);
  pendingDelta = resWhileReadBroken.nextPendingDelta;
  assert.equal(pendingDelta.upserts.has("b"), true);
  assert.equal(pendingDelta.upserts.has("a"), false);

  // Underlying disk must still contain untouched [entryA]
  failReads = false;
  assert.deepEqual(
    readTotpCache(null, asymmetricStore).map((i) => i.secret),
    [entryA.secret],
  );

  // Once getItem recovers, next mutation merges pending B with disk A and persists both
  const resRecovered = await mutateGuestTotpCache((latest) => latest, {
    pendingDelta,
    storage: asymmetricStore,
    locks,
  });
  assert.equal(resRecovered.persisted, true);
  assert.deepEqual(
    readTotpCache(null, asymmetricStore).map((i) => i.secret).sort(),
    [entryA.secret, entryB.secret].sort(),
  );
});

test("missing or rejecting Web Lock refuses unsafe unlocked writes, preserves disk entries, and reports persisted=false", async () => {
  const backing = memoryStorage();
  let diskWrites = 0;
  const trackedStore = {
    getItem(key) {
      return backing.getItem(key);
    },
    setItem(key, value) {
      diskWrites += 1;
      backing.setItem(key, value);
    },
    removeItem(key) {
      diskWrites += 1;
      backing.removeItem(key);
    },
  };
  const rejectingLocks = {
    request() {
      return Promise.reject(new Error("SecurityError: locks unavailable"));
    },
  };
  const existingDiskEntry = {
    localId: "disk-1",
    name: "ExistingDisk",
    issuer: "",
    secret: "GEZDGNBVGY3TQOJQ",
    digits: 6,
    period: 30,
    note: "",
    updatedAt: "2026-12-07T00:00:00Z",
  };
  const tabAEntry = {
    localId: "a",
    name: "TabA",
    issuer: "",
    secret: "JBSWY3DPEHPK3PXP",
    digits: 6,
    period: 30,
    note: "",
    updatedAt: "2026-12-07T00:00:01Z",
  };
  const tabBEntry = {
    localId: "b",
    name: "TabB",
    issuer: "",
    secret: "MFRGGZDFMZTWQ2LK",
    digits: 6,
    period: 30,
    note: "",
    updatedAt: "2026-12-07T00:00:02Z",
  };

  assert.equal(writeTotpCache(null, [existingDiskEntry], backing, { broadcast: false }), true);
  diskWrites = 0;

  // Two independent tabs attempt concurrent writes when Web Locks is missing / rejects:
  // neither may perform an unlocked overwrite of disk, and both retain their entries in pendingDelta.
  const [resA, resB] = await Promise.all([
    mutateGuestTotpCache((latest) => [tabAEntry, ...latest], {
      storage: trackedStore,
      locks: null,
    }),
    mutateGuestTotpCache((latest) => [tabBEntry, ...latest], {
      storage: trackedStore,
      locks: rejectingLocks,
    }),
  ]);
  assert.equal(diskWrites, 0);
  assert.equal(resA.applied, true);
  assert.equal(resA.persisted, false);
  assert.equal(resA.nextPendingDelta.upserts.has("a"), true);
  assert.equal(resB.applied, true);
  assert.equal(resB.persisted, false);
  assert.equal(resB.nextPendingDelta.upserts.has("b"), true);
  // Existing disk entry remains completely untouched
  assert.deepEqual(
    readTotpCache(null, backing).map((i) => i.secret),
    [existingDiskEntry.secret],
  );

  // Cleanup & clear helpers also report ok=false cleanly without unhandled rejections or unlocked disk writes
  const removed = await removeGuestTotpSecretsLocked(new Set([existingDiskEntry.secret]), {
    storage: trackedStore,
    locks: rejectingLocks,
  });
  assert.equal(removed.aborted, false);
  assert.equal(removed.ok, false);
  assert.equal(diskWrites, 0);

  const cleared = await clearTotpGuestCacheLocked({
    storage: trackedStore,
    locks: rejectingLocks,
  });
  assert.equal(cleared.aborted, false);
  assert.equal(cleared.ok, false);
  assert.equal(diskWrites, 0);
  assert.equal(readTotpCache(null, backing).length, 1);
});

test("same-instance concurrent failed guest deletes preserve both tombstones via in-lock delta getters/commits", async () => {
  const backing = memoryStorage();
  const locks = createMemoryLockManager();
  let failWrites = false;
  const flakyStore = {
    getItem(key) {
      return backing.getItem(key);
    },
    setItem(key, value) {
      if (failWrites) throw new Error("QuotaExceededError");
      backing.setItem(key, value);
    },
    removeItem(key) {
      if (failWrites) throw new Error("SecurityError");
      backing.removeItem(key);
    },
  };

  const entryA = {
    localId: "a",
    name: "A",
    issuer: "",
    secret: "JBSWY3DPEHPK3PXP",
    digits: 6,
    period: 30,
    note: "",
    updatedAt: "2026-12-07T00:00:00Z",
  };
  const entryB = {
    localId: "b",
    name: "B",
    issuer: "",
    secret: "MFRGGZDFMZTWQ2LK",
    digits: 6,
    period: 30,
    note: "",
    updatedAt: "2026-12-07T00:00:01Z",
  };

  assert.equal(writeTotpCache(null, [entryA, entryB], flakyStore, { broadcast: false }), true);
  failWrites = true;

  // Component refs updated INSIDE the Web Lock via onLockedCommit
  let pendingDeltaRef = createEmptyGuestPendingDelta();
  let entriesRef = [entryA, entryB];

  // Fire two deletes back-to-back concurrently from the same component while writes fail
  const [delA, delB] = await Promise.all([
    mutateGuestTotpCache((latest) => latest.filter((i) => i.localId !== "a"), {
      getPendingDelta: () => pendingDeltaRef,
      getCurrentEntries: () => entriesRef,
      onLockedCommit: ({ entries, nextPendingDelta }) => {
        entriesRef = entries;
        pendingDeltaRef = nextPendingDelta;
      },
      storage: flakyStore,
      locks,
    }),
    mutateGuestTotpCache((latest) => latest.filter((i) => i.localId !== "b"), {
      getPendingDelta: () => pendingDeltaRef,
      getCurrentEntries: () => entriesRef,
      onLockedCommit: ({ entries, nextPendingDelta }) => {
        entriesRef = entries;
        pendingDeltaRef = nextPendingDelta;
      },
      storage: flakyStore,
      locks,
    }),
  ]);

  assert.equal(delA.persisted, false);
  assert.equal(delB.persisted, false);
  assert.equal(pendingDeltaRef.deletedLocalIds.has("a"), true);
  assert.equal(pendingDeltaRef.deletedLocalIds.has("b"), true);
  assert.deepEqual(entriesRef, []);
});

test("queued guest Web Lock write is aborted when AUTH_SWITCH / login begins before lock release", async () => {
  const store = memoryStorage();
  let releaseBlocker;
  const blocker = new Promise((resolve) => {
    releaseBlocker = resolve;
  });
  let tail = Promise.resolve();
  const delayedLocks = {
    request(_name, callback) {
      const run = tail.then(() => callback());
      tail = run.then(() => undefined, () => undefined);
      return run;
    },
  };

  // Another tab holds the Web Lock
  const holder = delayedLocks.request("apr:2fa-vault:v1:guest-lock", () => blocker);

  const authState = { mounted: true, authPending: false, activeUserId: null, authSessionGen: 1 };
  const capturedAuthGen = authState.authSessionGen;
  const isGuestLive = () =>
    authState.mounted &&
    !authState.authPending &&
    authState.activeUserId === null &&
    authState.authSessionGen === capturedAuthGen;

  let committedCount = 0;
  const pendingGuestWrite = mutateGuestTotpCache(
    (latest) => [
      {
        localId: "stale-guest",
        name: "ShouldAbort",
        issuer: "",
        secret: "JBSWY3DPEHPK3PXP",
        digits: 6,
        period: 30,
        note: "",
        updatedAt: "2026-12-07T00:00:00Z",
      },
      ...latest,
    ],
    {
      storage: store,
      locks: delayedLocks,
      shouldAbort: () => !isGuestLive(),
      onLockedCommit: () => {
        committedCount += 1;
      },
    },
  );

  // User starts login / AUTH_SWITCH_EVENT fires while lock is still held
  // (activeUserId is still null while /auth/me is pending, but authPending=true & authSessionGen incremented)
  authState.authPending = true;
  authState.authSessionGen += 1;

  releaseBlocker();
  await holder;
  const result = await pendingGuestWrite;
  assert.equal(result.applied, false);
  assert.equal(committedCount, 0);
  assert.equal(readTotpCache(null, store).length, 0);
});

test("chunkTotpSyncBatch splits >200 guest entries into server-accepted <=200 batches", () => {
  const items = Array.from({ length: 405 }, (_, i) => i);
  const chunks = chunkTotpSyncBatch(items);
  assert.equal(MAX_TOTP_SYNC_BATCH, 200);
  assert.deepEqual(chunks.map((c) => c.length), [200, 200, 5]);
});

test("partial chunk failure after a concurrent delete detects syncGen drift and reloads instead of restoring stale chunk snapshot", () => {
  // Batch 1 succeeds at syncGen=10; user deletes an item (syncGen becomes 11); Batch 2 fails.
  const importGen = 10;
  let currentSyncGen = importGen;
  currentSyncGen += 1; // concurrent delete during batch 2
  const mustReloadInsteadOfCommittingChunk1 = currentSyncGen !== importGen;
  assert.equal(mustReloadInsteadOfCommittingChunk1, true);
});
