import { normalizeTotpSecret } from "@/lib/totp";

export const TOTP_GUEST_STORAGE_KEY = "apr:2fa-vault:v1:guest";
export const TOTP_USER_STORAGE_PREFIX = "apr:2fa-vault:v1:user:";
export const TOTP_CHANGE_EVENT = "apr:2fa-change";
export const TOTP_GUEST_LOCK_NAME = "apr:2fa-vault:v1:guest-lock";

export type LockManagerLike = {
  request<T>(name: string, callback: () => Promise<T> | T): Promise<T>;
};

export type TotpChangeEventDetail = {
  key: string;
  userId: number | null;
  sourceId?: string;
};

export type TotpChangeReaction =
  | "ignore"
  | "refresh_guest_banner"
  | "refresh_guest_cache"
  | "reload_cloud_vault";

export type LocalTotpEntry = {
  localId: string;
  remoteId?: number;
  name: string;
  issuer: string;
  secret: string;
  digits: 6 | 8;
  period: number;
  note: string;
  updatedAt: string;
};

export function totpStorageKey(userId: number | null): string {
  return userId === null ? TOTP_GUEST_STORAGE_KEY : `${TOTP_USER_STORAGE_PREFIX}${userId}`;
}

function getStore(storage?: Pick<Storage, "getItem" | "setItem" | "removeItem"> | null) {
  if (storage !== undefined) return storage;
  if (typeof window === "undefined") return null;
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

function sanitizeEntries(rawList: unknown): LocalTotpEntry[] {
  if (!Array.isArray(rawList)) return [];
  const valid: LocalTotpEntry[] = [];
  const seen = new Set<string>();
  for (const item of rawList) {
    if (!item || typeof item !== "object") continue;
    const record = item as Record<string, unknown>;
    const secret = normalizeTotpSecret(String(record.secret || ""));
    if (!secret || seen.has(secret)) continue;
    seen.add(secret);
    const rawDigits = Number(record.digits);
    const rawPeriod = Number(record.period);
    valid.push({
      localId: String(record.localId || `local-${secret.slice(0, 8)}`),
      remoteId: typeof record.remoteId === "number" ? record.remoteId : undefined,
      name: String(record.name || "").slice(0, 120),
      issuer: String(record.issuer || "").slice(0, 120),
      secret,
      digits: rawDigits === 8 ? 8 : 6,
      period: Number.isFinite(rawPeriod) && rawPeriod >= 15 && rawPeriod <= 120 ? Math.floor(rawPeriod) : 30,
      note: String(record.note || "").slice(0, 240),
      updatedAt: String(record.updatedAt || new Date().toISOString()),
    });
  }
  return valid;
}

export function readTotpCacheDetailed(
  userId: number | null,
  storage?: Pick<Storage, "getItem" | "setItem" | "removeItem"> | null,
): { ok: boolean; entries: LocalTotpEntry[] } {
  const store = getStore(storage);
  if (!store) return { ok: false, entries: [] };
  try {
    const raw = store.getItem(totpStorageKey(userId));
    if (raw === null) return { ok: true, entries: [] };
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return { ok: false, entries: [] };
    return { ok: true, entries: sanitizeEntries(parsed) };
  } catch {
    return { ok: false, entries: [] };
  }
}

export function readTotpCache(
  userId: number | null,
  storage?: Pick<Storage, "getItem" | "setItem" | "removeItem"> | null,
): LocalTotpEntry[] {
  return readTotpCacheDetailed(userId, storage).entries;
}

/**
 * Persist TOTP entries to localStorage. Returns `true` when persisted and
 * `false` when storage is unavailable or quota-exceeded so callers can warn.
 */
export function writeTotpCache(
  userId: number | null,
  entries: LocalTotpEntry[],
  storage?: Pick<Storage, "getItem" | "setItem" | "removeItem"> | null,
  options?: { broadcast?: boolean; sourceId?: string },
): boolean {
  const store = getStore(storage);
  if (!store) return false;
  const key = totpStorageKey(userId);
  try {
    if (userId === null && entries.length === 0) {
      try {
        store.removeItem(key);
      } catch {
        store.setItem(key, "[]");
      }
    } else {
      const serialized = JSON.stringify(entries);
      if (userId !== null && options?.broadcast === false && store.getItem(key) === serialized) {
        return true;
      }
      store.setItem(key, serialized);
    }
    if (options?.broadcast !== false && typeof window !== "undefined") {
      const detail: TotpChangeEventDetail = { key, userId, sourceId: options?.sourceId };
      if (typeof CustomEvent === "function") {
        window.dispatchEvent(new CustomEvent<TotpChangeEventDetail>(TOTP_CHANGE_EVENT, { detail }));
      } else {
        window.dispatchEvent(new Event(TOTP_CHANGE_EVENT));
      }
    }
    return true;
  } catch {
    return false;
  }
}

/**
 * Remove only explicitly confirmed guest secrets after a user-initiated import.
 * Reports `ok: false` along with the actual remaining entries if cleanup fails.
 */
export function removeGuestTotpSecrets(
  confirmedSecrets: ReadonlySet<string>,
  storage?: Pick<Storage, "getItem" | "setItem" | "removeItem"> | null,
): { ok: boolean; remaining: LocalTotpEntry[] } {
  const store = getStore(storage);
  if (!store) return { ok: false, remaining: [] };
  const diskRead = readTotpCacheDetailed(null, store);
  if (!diskRead.ok) return { ok: false, remaining: [] };
  if (diskRead.entries.length === 0) return { ok: true, remaining: [] };
  const remaining = diskRead.entries.filter((item) => !confirmedSecrets.has(item.secret));
  const ok = writeTotpCache(null, remaining, store, { broadcast: true });
  return { ok, remaining: ok ? remaining : readTotpCache(null, store) };
}

/**
 * Intersect server-returned secrets with the exact secrets requested in this
 * user-initiated import so cleanup never removes unrelated guest entries.
 */
export function filterConfirmedImportedSecrets(
  requestedSecrets: Iterable<string>,
  serverSecrets: Iterable<string>,
): Set<string> {
  const requested = new Set(requestedSecrets);
  const confirmed = new Set<string>();
  for (const secret of serverSecrets) {
    if (requested.has(secret)) {
      confirmed.add(secret);
    }
  }
  return confirmed;
}

/**
 * Decide how a mounted TOTP view should react to a cache-change event for `changedKey`.
 * - Signed-in + guest cache change: refresh the import banner only.
 * - Signed-in + own account cache change: treat as an invalidation signal and
 *   reload the authoritative cloud vault so concurrent tabs never drop edits.
 * - Guest + guest cache change: refresh from local guest cache (replaying pending delta).
 */
export function resolveTotpChangeReaction(
  activeUserId: number | null,
  changedKey: string | null | undefined,
): TotpChangeReaction {
  if (!changedKey) {
    return activeUserId !== null ? "reload_cloud_vault" : "refresh_guest_cache";
  }
  const expectedKey = totpStorageKey(activeUserId);
  if (changedKey !== expectedKey && changedKey !== TOTP_GUEST_STORAGE_KEY) {
    return "ignore";
  }
  if (activeUserId !== null && changedKey === TOTP_GUEST_STORAGE_KEY) {
    return "refresh_guest_banner";
  }
  return activeUserId !== null ? "reload_cloud_vault" : "refresh_guest_cache";
}

/**
 * Determine whether a single-item cloud mutation (add/edit/delete) must trigger
 * a full cloud vault reload because either the initial full sync has not yet
 * completed for this user or an in-flight full GET was invalidated by the write.
 */
export function shouldReloadCloudVaultAfterMutation(
  userId: number | null,
  syncedCloudUid: number | null,
  inFlightLoadUid: number | null,
): boolean {
  if (userId === null) return false;
  return syncedCloudUid !== userId || inFlightLoadUid === userId;
}

/**
 * Guard async cloud/storage callbacks against firing after component unmount,
 * logout, account switch, or a superseded sync/mutation generation.
 */
export function isVaultOperationLive(params: {
  mounted: boolean;
  activeUserId: number | null;
  requestUserId: number | null;
  currentGen: number;
  requestGen: number;
}): boolean {
  return (
    params.mounted &&
    params.activeUserId === params.requestUserId &&
    params.currentGen === params.requestGen
  );
}

function getLockManager(locks?: LockManagerLike | null): LockManagerLike | null {
  if (locks !== undefined) return locks;
  if (typeof globalThis !== "undefined" && globalThis.navigator && "locks" in globalThis.navigator) {
    const candidate = (globalThis.navigator as Navigator & { locks?: LockManagerLike }).locks;
    if (candidate && typeof candidate.request === "function") {
      return candidate;
    }
  }
  return null;
}

export type GuestLockOutcome<T> = { locked: true; value: T } | { locked: false };

/**
 * Execute `fn` only while holding the cross-tab Web Lock. If Web Locks is
 * unavailable or rejects (e.g. SecurityError in restricted browsing contexts),
 * returns `{ locked: false }` instead of performing an unsafe unlocked write.
 */
export async function withGuestTotpLock<T>(
  fn: () => Promise<T> | T,
  locks?: LockManagerLike | null,
): Promise<GuestLockOutcome<T>> {
  const manager = getLockManager(locks);
  if (!manager) {
    return { locked: false };
  }
  let entered = false;
  try {
    const value = await manager.request(TOTP_GUEST_LOCK_NAME, () => {
      entered = true;
      return fn();
    });
    return { locked: true, value };
  } catch (err) {
    if (!entered) {
      return { locked: false };
    }
    throw err;
  }
}

export type GuestPendingDelta = {
  /** Only entries actually added or edited locally while storage writes were failing (keyed by localId). */
  upserts: Map<string, LocalTotpEntry>;
  /** Local IDs explicitly deleted locally while storage writes were failing. */
  deletedLocalIds: Set<string>;
  /** Secrets explicitly deleted/confirmed-imported locally while storage writes were failing. */
  deletedSecrets: Set<string>;
};

export function createEmptyGuestPendingDelta(): GuestPendingDelta {
  return {
    upserts: new Map(),
    deletedLocalIds: new Set(),
    deletedSecrets: new Set(),
  };
}

export function hasGuestPendingDelta(delta: GuestPendingDelta): boolean {
  return delta.upserts.size > 0 || delta.deletedLocalIds.size > 0 || delta.deletedSecrets.size > 0;
}

function entriesEqual(a: LocalTotpEntry, b: LocalTotpEntry): boolean {
  return (
    a.localId === b.localId &&
    a.name === b.name &&
    a.issuer === b.issuer &&
    a.secret === b.secret &&
    a.digits === b.digits &&
    a.period === b.period &&
    a.note === b.note &&
    a.updatedAt === b.updatedAt
  );
}

/**
 * Replay only the actual local additions/edits/deletions onto the latest disk
 * snapshot (matching by stable localId and deduplicating secrets). Untouched
 * entries deleted or re-keyed by another tab on disk are never resurrected or duplicated.
 */
export function applyGuestPendingDelta(
  diskEntries: LocalTotpEntry[],
  delta: GuestPendingDelta,
): LocalTotpEntry[] {
  if (!hasGuestPendingDelta(delta)) {
    return diskEntries;
  }
  const survivingDisk = diskEntries.filter(
    (item) => !delta.deletedLocalIds.has(item.localId) && !delta.deletedSecrets.has(item.secret),
  );
  const result = [...survivingDisk];
  // Replay local upserts on top of surviving disk items, replacing any item with
  // the same localId or secret so localIds and secrets remain strictly unique.
  for (const upserted of delta.upserts.values()) {
    const existingIdx = result.findIndex(
      (row) => row.localId === upserted.localId || row.secret === upserted.secret,
    );
    const cleaned = result.filter(
      (row) => row.localId !== upserted.localId && row.secret !== upserted.secret,
    );
    if (existingIdx >= 0 && existingIdx <= cleaned.length) {
      cleaned.splice(existingIdx, 0, upserted);
    } else {
      cleaned.unshift(upserted);
    }
    result.length = 0;
    result.push(...cleaned);
  }
  return result;
}

/**
 * Fold a failed mutation's diff (base -> next) into the pending local delta,
 * recording only entries that this mutation actually added, modified, or removed.
 */
export function mergeFailedGuestMutationIntoDelta(
  prevDelta: GuestPendingDelta,
  base: LocalTotpEntry[],
  next: LocalTotpEntry[],
): GuestPendingDelta {
  const upserts = new Map(prevDelta.upserts);
  const deletedLocalIds = new Set(prevDelta.deletedLocalIds);
  const deletedSecrets = new Set(prevDelta.deletedSecrets);

  const baseById = new Map(base.map((item) => [item.localId, item]));
  const nextById = new Map(next.map((item) => [item.localId, item]));

  for (const item of next) {
    const prev = baseById.get(item.localId);
    if (!prev || !entriesEqual(prev, item)) {
      upserts.set(item.localId, item);
      deletedLocalIds.delete(item.localId);
      deletedSecrets.delete(item.secret);
    }
  }
  for (const oldItem of base) {
    if (!nextById.has(oldItem.localId)) {
      upserts.delete(oldItem.localId);
      deletedLocalIds.add(oldItem.localId);
      deletedSecrets.add(oldItem.secret);
    }
  }
  return { upserts, deletedLocalIds, deletedSecrets };
}

export const MAX_TOTP_SYNC_BATCH = 200;

export function chunkTotpSyncBatch<T>(items: T[], batchSize: number = MAX_TOTP_SYNC_BATCH): T[][] {
  const size = Math.max(1, Math.floor(batchSize));
  const chunks: T[][] = [];
  for (let i = 0; i < items.length; i += size) {
    chunks.push(items.slice(i, i + size));
  }
  return chunks;
}

/**
 * Atomically read, update, and persist the guest TOTP cache inside a cross-tab
 * Web Lock so two independent guest tabs cannot overwrite each other's writes,
 * while reading & committing pending local deltas INSIDE the lock so rapid
 * same-instance calls cannot drop each other's tombstones or edits.
 */
export async function mutateGuestTotpCache(
  updater: (latest: LocalTotpEntry[]) => LocalTotpEntry[] | null,
  options?: {
    pendingDelta?: GuestPendingDelta;
    getPendingDelta?: () => GuestPendingDelta;
    currentEntries?: LocalTotpEntry[];
    getCurrentEntries?: () => LocalTotpEntry[];
    onLockedCommit?: (result: {
      entries: LocalTotpEntry[];
      nextPendingDelta: GuestPendingDelta;
      persisted: boolean;
    }) => void;
    storage?: Pick<Storage, "getItem" | "setItem" | "removeItem"> | null;
    locks?: LockManagerLike | null;
    sourceId?: string;
    shouldAbort?: () => boolean;
  },
): Promise<{
  applied: boolean;
  persisted: boolean;
  entries: LocalTotpEntry[];
  nextPendingDelta: GuestPendingDelta;
}> {
  const resolveDelta = () =>
    options?.getPendingDelta?.() ?? options?.pendingDelta ?? createEmptyGuestPendingDelta();
  const resolveCurrentEntries = () =>
    options?.getCurrentEntries?.() ?? options?.currentEntries ?? [];

  const outcome = await withGuestTotpLock(() => {
    const prevDelta = resolveDelta();
    if (options?.shouldAbort?.()) {
      return { applied: false, persisted: false, entries: [], nextPendingDelta: prevDelta };
    }
    const diskRead = readTotpCacheDetailed(null, options?.storage);
    if (!diskRead.ok) {
      // Reading failed (transient storage error or corrupted JSON): never overwrite
      // disk with a partial array; keep the mutation in pendingDelta for safe retry.
      const fallbackBase = applyGuestPendingDelta(resolveCurrentEntries(), prevDelta);
      const next = updater(fallbackBase);
      if (next === null) {
        return { applied: false, persisted: false, entries: fallbackBase, nextPendingDelta: prevDelta };
      }
      const nextPendingDelta = mergeFailedGuestMutationIntoDelta(prevDelta, fallbackBase, next);
      options?.onLockedCommit?.({ entries: next, nextPendingDelta, persisted: false });
      return { applied: true, persisted: false, entries: next, nextPendingDelta };
    }
    const base = applyGuestPendingDelta(diskRead.entries, prevDelta);
    const next = updater(base);
    if (next === null) {
      return { applied: false, persisted: false, entries: base, nextPendingDelta: prevDelta };
    }
    const persisted = writeTotpCache(null, next, options?.storage, {
      sourceId: options?.sourceId,
    });
    const nextPendingDelta = persisted
      ? createEmptyGuestPendingDelta()
      : mergeFailedGuestMutationIntoDelta(prevDelta, base, next);
    options?.onLockedCommit?.({ entries: next, nextPendingDelta, persisted });
    return { applied: true, persisted, entries: next, nextPendingDelta };
  }, options?.locks);

  if (outcome.locked) {
    return outcome.value;
  }

  // Without cross-tab lock support, refuse unlocked disk writes to avoid silently
  // clobbering concurrent tabs; retain the change in memory/pendingDelta and report
  // persisted: false so the UI prompts the user to sign in or back up manually.
  const prevDelta = resolveDelta();
  if (options?.shouldAbort?.()) {
    return { applied: false, persisted: false, entries: [], nextPendingDelta: prevDelta };
  }
  const diskRead = readTotpCacheDetailed(null, options?.storage);
  const seed = diskRead.ok ? diskRead.entries : resolveCurrentEntries();
  const fallbackBase = applyGuestPendingDelta(seed, prevDelta);
  const next = updater(fallbackBase);
  if (next === null) {
    return { applied: false, persisted: false, entries: fallbackBase, nextPendingDelta: prevDelta };
  }
  const nextPendingDelta = mergeFailedGuestMutationIntoDelta(prevDelta, fallbackBase, next);
  options?.onLockedCommit?.({ entries: next, nextPendingDelta, persisted: false });
  return { applied: true, persisted: false, entries: next, nextPendingDelta };
}

export async function removeGuestTotpSecretsLocked(
  confirmedSecrets: ReadonlySet<string>,
  options?: {
    storage?: Pick<Storage, "getItem" | "setItem" | "removeItem"> | null;
    locks?: LockManagerLike | null;
    shouldAbort?: () => boolean;
  },
): Promise<{ aborted: boolean; ok: boolean; remaining: LocalTotpEntry[] }> {
  const outcome = await withGuestTotpLock(() => {
    if (options?.shouldAbort?.()) {
      return { aborted: true, ok: false, remaining: [] };
    }
    const res = removeGuestTotpSecrets(confirmedSecrets, options?.storage);
    return { aborted: false, ...res };
  }, options?.locks);
  if (outcome.locked) {
    return outcome.value;
  }
  return {
    aborted: Boolean(options?.shouldAbort?.()),
    ok: false,
    remaining: readTotpCache(null, options?.storage),
  };
}

export async function clearTotpGuestCacheLocked(options?: {
  storage?: Pick<Storage, "getItem" | "setItem" | "removeItem"> | null;
  locks?: LockManagerLike | null;
  shouldAbort?: () => boolean;
}): Promise<{ aborted: boolean; ok: boolean }> {
  const outcome = await withGuestTotpLock(() => {
    if (options?.shouldAbort?.()) {
      return { aborted: true, ok: false };
    }
    return { aborted: false, ok: clearTotpGuestCache(options?.storage) };
  }, options?.locks);
  if (outcome.locked) {
    return outcome.value;
  }
  return {
    aborted: Boolean(options?.shouldAbort?.()),
    ok: false,
  };
}

export function clearTotpGuestCache(
  storage?: Pick<Storage, "getItem" | "setItem" | "removeItem"> | null,
): boolean {
  return writeTotpCache(null, [], storage, { broadcast: true });
}

export function makeLocalTotpId(): string {
  if (typeof globalThis.crypto?.randomUUID === "function") {
    return globalThis.crypto.randomUUID();
  }
  return `totp-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}
