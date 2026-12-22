"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowsClockwise,
  Check,
  CloudCheck,
  Copy,
  DeviceMobile,
  Eye,
  EyeSlash,
  Key,
  MagnifyingGlass,
  PencilSimple,
  Plus,
  Trash,
  UploadSimple,
  WarningCircle,
  X,
} from "@phosphor-icons/react";
import { LoginModal } from "@/components/login-modal";
import { SlidingThumb } from "@/components/motion/sliding-segments";
import { copyToClipboard } from "@/lib/spring";
import {
  AUTH_SWITCH_EVENT,
  AUTH_EPOCH_STORAGE_KEY,
  deleteUserTotpEntry,
  fetchAuthMe,
  fetchUserTotpEntries,
  saveUserTotpEntry,
  syncUserTotpEntries,
  updateUserTotpEntry,
} from "@/lib/auth-client";
import {
  formatTotpCode,
  generateTotpCode,
  maskTotpSecret,
  normalizeTotpSecret,
  parseTotpBatch,
  parseTotpLine,
  totpRemainingSeconds,
} from "@/lib/totp";
import {
  MAX_TOTP_SYNC_BATCH,
  TOTP_CHANGE_EVENT,
  applyGuestPendingDelta,
  chunkTotpSyncBatch,
  clearTotpGuestCacheLocked,
  createEmptyGuestPendingDelta,
  filterConfirmedImportedSecrets,
  hasGuestPendingDelta,
  isVaultOperationLive,
  makeLocalTotpId,
  mutateGuestTotpCache,
  readTotpCache,
  removeGuestTotpSecretsLocked,
  resolveTotpChangeReaction,
  shouldReloadCloudVaultAfterMutation,
  writeTotpCache,
  type GuestPendingDelta,
  type LocalTotpEntry,
  type TotpChangeEventDetail,
} from "@/lib/totp-storage";
import type { AuthSessionState, UserTotpEntry } from "@/lib/types";

function fromRemote(entry: UserTotpEntry): LocalTotpEntry {
  return {
    localId: `remote-${entry.id}`,
    remoteId: entry.id,
    name: entry.name || "",
    issuer: entry.issuer || "",
    secret: entry.secret,
    digits: entry.digits === 8 ? 8 : 6,
    period: entry.period || 30,
    note: entry.note || "",
    updatedAt: entry.updated_at || entry.created_at || new Date().toISOString(),
  };
}

function resolveSyncMessage(
  syncState: "idle" | "syncing" | "synced" | "error",
  syncError: string | null,
): string {
  if (syncState === "syncing") return "正在从云端同步 2FA 密钥…";
  if (syncState === "error") {
    return syncError || "云端同步失败，当前展示已缓存的账号记录";
  }
  return "已登录 · 密钥加密同步至云端并缓存于本机";
}

export function TotpVault({
  mode = "page",
  knownUserId,
}: {
  mode?: "page" | "compact";
  knownUserId?: number | null;
}) {
  const [session, setSession] = useState<AuthSessionState | null>(() => {
    if (knownUserId === undefined) return null;
    if (knownUserId === null) return { authenticated: false, user: null };
    return {
      authenticated: true,
      user: { id: knownUserId, email: null, nickname: "", avatar_url: "", has_qq_bound: false, created_at: "" },
    };
  });
  const [entries, setEntries] = useState<LocalTotpEntry[]>([]);
  const [codes, setCodes] = useState<Record<string, string>>({});
  const [nowMs, setNowMs] = useState<number>(() => Date.now());
  const [syncState, setSyncState] = useState<"idle" | "syncing" | "synced" | "error">("idle");
  const [syncError, setSyncError] = useState<string | null>(null);
  const [guestEntriesAvailable, setGuestEntriesAvailable] = useState<LocalTotpEntry[]>([]);
  const [importingGuest, setImportingGuest] = useState(false);
  const [showLoginModal, setShowLoginModal] = useState(false);

  // Add form state
  const [inputMode, setInputMode] = useState<"single" | "batch">("single");
  const [nameInput, setNameInput] = useState("");
  const [secretInput, setSecretInput] = useState("");
  const [noteInput, setNoteInput] = useState("");
  const [batchInput, setBatchInput] = useState("");
  const [formMsg, setFormMsg] = useState<{ type: "success" | "error"; text: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const [showAddForm, setShowAddForm] = useState(mode === "page");

  // Filter & item interaction state
  const [query, setQuery] = useState("");
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [revealedIds, setRevealedIds] = useState<Record<string, boolean>>({});
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editName, setEditName] = useState("");
  const [editNote, setEditNote] = useState("");
  const [editSecret, setEditSecret] = useState("");
  const [editSaving, setEditSaving] = useState(false);

  const userId = session?.authenticated && session.user ? session.user.id : null;
  const authPending = session === null;
  // Track active user, monotonic auth-request generation, sync generation, and
  // unsaved-in-memory guest snapshot (including empty `[]`) so out-of-order
  // /auth/me replies, stale syncs, or cross-tab switches never leak/lose data.
  const activeUserIdRef = useRef<number | null>(userId);
  const authPendingRef = useRef<boolean>(authPending);
  const authSessionGenRef = useRef(0);
  const instanceIdRef = useRef<string>("");
  const mountedRef = useRef(true);
  const authReqGenRef = useRef(0);
  const syncGenRef = useRef(0);
  const syncedCloudUidRef = useRef<number | null>(null);
  const inFlightLoadUidRef = useRef<number | null>(null);
  const importOpGenRef = useRef(0);
  const saveOpGenRef = useRef(0);
  const editOpGenRef = useRef(0);
  const entriesRef = useRef<LocalTotpEntry[]>(entries);
  const guestPendingDeltaRef = useRef<GuestPendingDelta>(createEmptyGuestPendingDelta());

  const getInstanceId = useCallback(() => {
    if (!instanceIdRef.current) {
      instanceIdRef.current = makeLocalTotpId();
    }
    return instanceIdRef.current;
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      activeUserIdRef.current = null;
      authPendingRef.current = true;
      authSessionGenRef.current += 1;
      authReqGenRef.current += 1;
      syncGenRef.current += 1;
      syncedCloudUidRef.current = null;
      inFlightLoadUidRef.current = null;
      importOpGenRef.current += 1;
      saveOpGenRef.current += 1;
      editOpGenRef.current += 1;
    };
  }, []);

  useEffect(() => {
    entriesRef.current = entries;
  }, [entries]);

  useEffect(() => {
    activeUserIdRef.current = userId;
    authPendingRef.current = authPending;
    if (syncedCloudUidRef.current !== userId) {
      syncedCloudUidRef.current = null;
    }
    if (inFlightLoadUidRef.current !== userId) {
      inFlightLoadUidRef.current = null;
    }
  }, [userId, authPending]);

  const computeAvailableGuestEntries = useCallback((cloudEntries: LocalTotpEntry[]): LocalTotpEntry[] => {
    const cloudSecrets = new Set(cloudEntries.map((item) => item.secret));
    const source = applyGuestPendingDelta(readTotpCache(null), guestPendingDeltaRef.current);
    return source.filter((item) => !cloudSecrets.has(item.secret));
  }, []);

  const wipeSensitiveUiState = useCallback(() => {
    authSessionGenRef.current += 1;
    syncGenRef.current += 1;
    syncedCloudUidRef.current = null;
    inFlightLoadUidRef.current = null;
    importOpGenRef.current += 1;
    saveOpGenRef.current += 1;
    editOpGenRef.current += 1;
    entriesRef.current = [];
    setEntries([]);
    setCodes({});
    setRevealedIds({});
    setEditingId(null);
    setEditName("");
    setEditNote("");
    setEditSecret("");
    setEditSaving(false);
    setSaving(false);
    setImportingGuest(false);
    setNameInput("");
    setNoteInput("");
    setSecretInput("");
    setBatchInput("");
    setFormMsg(null);
    setGuestEntriesAvailable([]);
    setSyncState("idle");
    setSyncError(null);
  }, []);

  /**
   * Atomically update entries for `targetUid` only if it is still the active account.
   * Advances `syncGenRef` and settles any invalidated `syncing` status so edits/deletes
   * during sync never leave the UI stuck in "正在同步".
   */
  const commitEntries = useCallback(
    (
      targetUid: number | null,
      updater: (current: LocalTotpEntry[]) => LocalTotpEntry[],
      options?: { settleSyncing?: boolean },
    ): { applied: boolean; persisted: boolean } => {
      if (!mountedRef.current || activeUserIdRef.current !== targetUid) {
        return { applied: false, persisted: false };
      }
      syncGenRef.current += 1;
      const next = updater(entriesRef.current);
      entriesRef.current = next;
      setEntries(next);
      if (options?.settleSyncing !== false) {
        setSyncState((prev) => {
          if (prev !== "syncing") return prev;
          if (targetUid === null) return "idle";
          return syncedCloudUidRef.current === targetUid ? "synced" : prev;
        });
      }
      const persisted = writeTotpCache(targetUid, next, undefined, { sourceId: getInstanceId() });
      if (targetUid !== null) {
        setGuestEntriesAvailable(computeAvailableGuestEntries(next));
      }
      return { applied: true, persisted };
    },
    [computeAvailableGuestEntries, getInstanceId],
  );

  /**
   * Cross-tab & same-instance atomic read-modify-write for guest cache entries:
   * - Captures `authSessionGenRef` at start and checks it inside `shouldAbort`
   *   and after lock completion so starting login/AUTH_SWITCH permanently aborts
   *   any queued guest callback before it can touch storage or React state.
   * - Reads & updates `guestPendingDeltaRef` and `entriesRef` INSIDE the Web Lock
   *   so rapid same-instance failed mutations never drop each other's tombstones.
   */
  const commitGuestEntries = useCallback(
    async (
      updater: (latest: LocalTotpEntry[]) => LocalTotpEntry[] | null,
    ): Promise<{ applied: boolean; persisted: boolean }> => {
      if (!mountedRef.current || authPendingRef.current || activeUserIdRef.current !== null) {
        return { applied: false, persisted: false };
      }
      const capturedAuthGen = authSessionGenRef.current;
      const isGuestSessionStillLive = () =>
        mountedRef.current &&
        !authPendingRef.current &&
        activeUserIdRef.current === null &&
        authSessionGenRef.current === capturedAuthGen;

      const result = await mutateGuestTotpCache(updater, {
        getPendingDelta: () => guestPendingDeltaRef.current,
        getCurrentEntries: () => entriesRef.current,
        onLockedCommit: (committed) => {
          if (!isGuestSessionStillLive()) return;
          guestPendingDeltaRef.current = committed.nextPendingDelta;
          entriesRef.current = committed.entries;
        },
        sourceId: getInstanceId(),
        shouldAbort: () => !isGuestSessionStillLive(),
      });
      if (!result.applied || !isGuestSessionStillLive()) {
        return { applied: false, persisted: false };
      }
      syncGenRef.current += 1;
      entriesRef.current = result.entries;
      setEntries(result.entries);
      setSyncState((prev) => (prev === "syncing" ? "idle" : prev));
      guestPendingDeltaRef.current = result.nextPendingDelta;
      return { applied: true, persisted: result.persisted };
    },
    [getInstanceId],
  );

  // Resolve auth state when not explicitly passed by parent (e.g., on /tools/2fa),
  // wiping displayed secrets immediately on account switch before /auth/me settles.
  useEffect(() => {
    if (knownUserId !== undefined) {
      authSessionGenRef.current += 1;
      authReqGenRef.current += 1;
      authPendingRef.current = false;
      if (knownUserId === null) {
        setSession({ authenticated: false, user: null });
      } else {
        setSession({
          authenticated: true,
          user: { id: knownUserId, email: null, nickname: "", avatar_url: "", has_qq_bound: false, created_at: "" },
        });
      }
      return;
    }
    let cancelled = false;
    const loadSession = (clearCurrentFirst: boolean) => {
      authReqGenRef.current += 1;
      const reqGen = authReqGenRef.current;
      if (clearCurrentFirst) {
        activeUserIdRef.current = null;
        authPendingRef.current = true;
        wipeSensitiveUiState();
        setSession(null);
      }
      fetchAuthMe()
        .then((next) => {
          if (!cancelled && authReqGenRef.current === reqGen) {
            authSessionGenRef.current += 1;
            authPendingRef.current = false;
            setSession(next);
          }
        })
        .catch(() => {
          if (!cancelled && authReqGenRef.current === reqGen) {
            authSessionGenRef.current += 1;
            authPendingRef.current = false;
            setSession({ authenticated: false, user: null });
          }
        });
    };
    const handleAuthSwitch = () => loadSession(true);
    const handleCrossTabAuth = (event: StorageEvent) => {
      if (event.key === AUTH_EPOCH_STORAGE_KEY) {
        loadSession(true);
      }
    };
    loadSession(false);
    window.addEventListener(AUTH_SWITCH_EVENT, handleAuthSwitch);
    window.addEventListener("storage", handleCrossTabAuth);
    return () => {
      cancelled = true;
      window.removeEventListener(AUTH_SWITCH_EVENT, handleAuthSwitch);
      window.removeEventListener("storage", handleCrossTabAuth);
    };
  }, [knownUserId, wipeSensitiveUiState]);

  // Pure read-only load of the active account's cloud vault. Guest entries are
  // never auto-uploaded silently across accounts; instead, the user can review
  // and explicitly import any local guest entries into the current account.
  const loadAndSync = useCallback(async (uid: number | null) => {
    syncGenRef.current += 1;
    const myGen = syncGenRef.current;
    const cached = readTotpCache(uid);

    if (uid === null) {
      syncedCloudUidRef.current = null;
      inFlightLoadUidRef.current = null;
      const guestMerged = applyGuestPendingDelta(cached, guestPendingDeltaRef.current);
      entriesRef.current = guestMerged;
      setEntries(guestMerged);
      setGuestEntriesAvailable([]);
      setSyncState("idle");
      setSyncError(null);
      return;
    }

    inFlightLoadUidRef.current = uid;
    if (syncedCloudUidRef.current !== uid) {
      entriesRef.current = cached;
      setEntries(cached);
      setGuestEntriesAvailable(computeAvailableGuestEntries(cached));
    }
    setSyncState("syncing");
    setSyncError(null);

    try {
      const fetched = await fetchUserTotpEntries(uid);
      if (
        !isVaultOperationLive({
          mounted: mountedRef.current,
          activeUserId: activeUserIdRef.current,
          requestUserId: uid,
          currentGen: syncGenRef.current,
          requestGen: myGen,
        })
      ) {
        return;
      }
      const merged = fetched.items.map(fromRemote);
      syncedCloudUidRef.current = uid;
      inFlightLoadUidRef.current = null;
      entriesRef.current = merged;
      writeTotpCache(uid, merged, undefined, { broadcast: false });
      setEntries(merged);
      setGuestEntriesAvailable(computeAvailableGuestEntries(merged));
      setSyncState("synced");
    } catch (err) {
      if (
        !isVaultOperationLive({
          mounted: mountedRef.current,
          activeUserId: activeUserIdRef.current,
          requestUserId: uid,
          currentGen: syncGenRef.current,
          requestGen: myGen,
        })
      ) {
        return;
      }
      inFlightLoadUidRef.current = null;
      setSyncState("error");
      setSyncError(err instanceof Error ? err.message : "云端同步失败，当前展示本机账号缓存");
    }
  }, [computeAvailableGuestEntries]);

  const handleImportGuestToCloud = async () => {
    const requestUid = activeUserIdRef.current;
    if (requestUid === null || authPending || importingGuest) return;
    const toImport = computeAvailableGuestEntries(entriesRef.current);
    if (toImport.length === 0) {
      setGuestEntriesAvailable([]);
      return;
    }

    importOpGenRef.current += 1;
    const opGen = importOpGenRef.current;
    setImportingGuest(true);
    setFormMsg(null);
    const invalidatedInFlightLoad = inFlightLoadUidRef.current === requestUid;
    if (invalidatedInFlightLoad) {
      inFlightLoadUidRef.current = null;
    }
    syncGenRef.current += 1;
    const importGen = syncGenRef.current;
    const chunks = chunkTotpSyncBatch(toImport, MAX_TOTP_SYNC_BATCH);
    let totalConfirmed = 0;
    let anyCleanupFailed = false;
    let latestServerItems: UserTotpEntry[] | null = null;
    try {
      for (const chunk of chunks) {
        const res = await syncUserTotpEntries(
          chunk.map((item) => ({
            name: item.name,
            issuer: item.issuer,
            secret: item.secret,
            digits: item.digits,
            period: item.period,
            note: item.note,
          })),
          requestUid,
        );
        if (
          !isVaultOperationLive({
            mounted: mountedRef.current,
            activeUserId: activeUserIdRef.current,
            requestUserId: requestUid,
            currentGen: importOpGenRef.current,
            requestGen: opGen,
          })
        ) {
          return;
        }
        latestServerItems = res.items;
        const confirmedSecrets = filterConfirmedImportedSecrets(
          chunk.map((item) => item.secret),
          res.items.map((item) => item.secret),
        );
        const cleanup = await removeGuestTotpSecretsLocked(confirmedSecrets, {
          shouldAbort: () =>
            !isVaultOperationLive({
              mounted: mountedRef.current,
              activeUserId: activeUserIdRef.current,
              requestUserId: requestUid,
              currentGen: importOpGenRef.current,
              requestGen: opGen,
            }),
        });
        if (
          cleanup.aborted ||
          !isVaultOperationLive({
            mounted: mountedRef.current,
            activeUserId: activeUserIdRef.current,
            requestUserId: requestUid,
            currentGen: importOpGenRef.current,
            requestGen: opGen,
          })
        ) {
          return;
        }
        totalConfirmed += confirmedSecrets.size;
        if (!cleanup.ok) anyCleanupFailed = true;
        if (hasGuestPendingDelta(guestPendingDeltaRef.current)) {
          const nextUpserts = new Map(guestPendingDeltaRef.current.upserts);
          const nextDeletedLocalIds = new Set(guestPendingDeltaRef.current.deletedLocalIds);
          const nextDeletedSecrets = new Set(guestPendingDeltaRef.current.deletedSecrets);
          for (const [id, entry] of nextUpserts.entries()) {
            if (confirmedSecrets.has(entry.secret)) {
              nextUpserts.delete(id);
            }
          }
          if (!cleanup.ok) {
            for (const secret of confirmedSecrets) {
              nextDeletedSecrets.add(secret);
            }
          }
          guestPendingDeltaRef.current = {
            upserts: nextUpserts,
            deletedLocalIds: nextDeletedLocalIds,
            deletedSecrets: nextDeletedSecrets,
          };
        }
      }

      if (syncGenRef.current !== importGen) {
        void loadAndSync(requestUid);
        return;
      }
      if (latestServerItems) {
        const merged = latestServerItems.map(fromRemote);
        syncedCloudUidRef.current = requestUid;
        inFlightLoadUidRef.current = null;
        commitEntries(requestUid, () => merged);
        setSyncState("synced");
      }
      if (anyCleanupFailed) {
        setFormMsg({
          type: "error",
          text: `已将 ${totalConfirmed} 条本地密钥导入云端，但清理本机访客缓存失败，请手动清空浏览器缓存`,
        });
      } else {
        setFormMsg({ type: "success", text: `已将 ${totalConfirmed} 条本地访客密钥导入当前账号云端` });
      }
    } catch (err) {
      if (
        isVaultOperationLive({
          mounted: mountedRef.current,
          activeUserId: activeUserIdRef.current,
          requestUserId: requestUid,
          currentGen: importOpGenRef.current,
          requestGen: opGen,
        })
      ) {
        if (latestServerItems) {
          if (syncGenRef.current !== importGen) {
            void loadAndSync(requestUid);
          } else {
            const merged = latestServerItems.map(fromRemote);
            syncedCloudUidRef.current = requestUid;
            inFlightLoadUidRef.current = null;
            commitEntries(requestUid, () => merged);
            setSyncState("synced");
          }
        }
        const reason = err instanceof Error ? err.message : "导入本地密钥失败，请重试";
        setFormMsg({
          type: "error",
          text: totalConfirmed > 0
            ? `已导入前 ${totalConfirmed} 条密钥，后续批次失败（剩余未确认条目已保留在访客缓存中）：${reason}`
            : reason,
        });
        if (
          !latestServerItems &&
          shouldReloadCloudVaultAfterMutation(
            requestUid,
            syncedCloudUidRef.current,
            invalidatedInFlightLoad ? requestUid : inFlightLoadUidRef.current,
          )
        ) {
          void loadAndSync(requestUid);
        }
      }
    } finally {
      if (mountedRef.current && importOpGenRef.current === opGen) {
        setImportingGuest(false);
      }
    }
  };

  const handleClearGuestCache = async () => {
    if (!window.confirm("确定清空本机未登录时保存的访客 2FA 缓存吗？已同步到云端的账号数据不受影响。")) {
      return;
    }
    try {
      const res = await clearTotpGuestCacheLocked({
        shouldAbort: () => !mountedRef.current,
      });
      if (res.aborted || !mountedRef.current) return;
      if (res.ok) {
        guestPendingDeltaRef.current = createEmptyGuestPendingDelta();
      }
      setGuestEntriesAvailable(res.ok ? [] : computeAvailableGuestEntries(entriesRef.current));
      if (!res.ok) {
        setFormMsg({ type: "error", text: "清空本机访客缓存失败，请检查浏览器存储权限" });
      }
    } catch {
      if (!mountedRef.current) return;
      setGuestEntriesAvailable(computeAvailableGuestEntries(entriesRef.current));
      setFormMsg({ type: "error", text: "清空本机访客缓存失败，请检查浏览器存储权限" });
    }
  };

  useEffect(() => {
    // Do NOT expose guest entries or allow writes while auth session is still resolving.
    if (session === null) {
      return;
    }
    void loadAndSync(userId);
  }, [session, userId, loadAndSync]);

  // Keep multiple views / tabs in sync:
  // - Guest cache updates refresh local guest view (replaying any local pending delta).
  // - Signed-in account cache updates from another tab/view act as an invalidation
  //   signal and reload the authoritative server vault so concurrent tabs never drop edits.
  useEffect(() => {
    const handleCacheKeyChange = (changedKey: string | null | undefined) => {
      if (session === null) return;
      const currentUid = activeUserIdRef.current;
      const reaction = resolveTotpChangeReaction(currentUid, changedKey);
      if (reaction === "ignore") return;
      if (reaction === "refresh_guest_banner") {
        setGuestEntriesAvailable(computeAvailableGuestEntries(entriesRef.current));
        return;
      }
      if (reaction === "reload_cloud_vault" && currentUid !== null) {
        void loadAndSync(currentUid);
        return;
      }
      syncGenRef.current += 1;
      const latest = applyGuestPendingDelta(readTotpCache(null), guestPendingDeltaRef.current);
      entriesRef.current = latest;
      setEntries(latest);
      setSyncState((prev) => (prev === "syncing" ? "idle" : prev));
    };
    const handleTotpChange = (event: Event) => {
      const detail = (event as CustomEvent<TotpChangeEventDetail | undefined>).detail;
      if (detail?.sourceId && detail.sourceId === instanceIdRef.current) {
        return;
      }
      handleCacheKeyChange(detail?.key);
    };
    const handleStorage = (event: StorageEvent) => {
      handleCacheKeyChange(event.key);
    };
    window.addEventListener(TOTP_CHANGE_EVENT, handleTotpChange);
    window.addEventListener("storage", handleStorage);
    return () => {
      window.removeEventListener(TOTP_CHANGE_EVENT, handleTotpChange);
      window.removeEventListener("storage", handleStorage);
    };
  }, [session, computeAvailableGuestEntries, loadAndSync]);

  // 1-second timer for live countdown.
  useEffect(() => {
    setNowMs(Date.now());
    const timer = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  // Recompute TOTP codes whenever entries change or any entry enters a new time window.
  const timeStepSignature = useMemo(() => {
    const sec = Math.floor(nowMs / 1000);
    const periods = [...new Set(entries.map((item) => item.period || 30))].sort((a, b) => a - b);
    return periods.map((p) => `${p}:${Math.floor(sec / p)}`).join(",");
  }, [entries, nowMs]);

  useEffect(() => {
    let cancelled = false;
    if (entries.length === 0) {
      setCodes({});
      return;
    }
    const computeTimestamp = Date.now();
    Promise.all(
      entries.map(async (item) => {
        try {
          const code = await generateTotpCode(item.secret, {
            digits: item.digits,
            period: item.period,
            timestampMs: computeTimestamp,
          });
          return [item.localId, code] as const;
        } catch {
          return [item.localId, "------"] as const;
        }
      }),
    ).then((pairs) => {
      if (cancelled) return;
      const next: Record<string, string> = {};
      for (const [id, code] of pairs) {
        next[id] = code;
      }
      setCodes(next);
    });
    return () => {
      cancelled = true;
    };
  }, [entries, timeStepSignature]);

  const handleCopy = async (id: string, text: string) => {
    if (!text || text.includes("-")) return;
    const ok = await copyToClipboard(text);
    if (ok) {
      setCopiedId(id);
      window.setTimeout(() => {
        setCopiedId((current) => (current === id ? null : current));
      }, 1800);
    } else {
      setFormMsg({ type: "error", text: "复制失败，请手动选中验证码复制" });
    }
  };

  const handleSingleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setFormMsg(null);
    const parsed = parseTotpLine(secretInput, nameInput);
    if (!parsed) {
      setFormMsg({ type: "error", text: "请输入有效的 Base32 密钥、SHA-1 otpauth:// 链接或 名称|密钥 格式" });
      return;
    }
    const resolvedName = (nameInput.trim() || parsed.name || "未命名 2FA").slice(0, 120);
    const resolvedNote = noteInput.trim().slice(0, 240);
    const requestUid = activeUserIdRef.current;
    saveOpGenRef.current += 1;
    const opGen = saveOpGenRef.current;

    setSaving(true);
    try {
      if (requestUid !== null) {
        const saved = await saveUserTotpEntry(
          {
            name: resolvedName,
            issuer: parsed.issuer,
            secret: parsed.secret,
            digits: parsed.digits,
            period: parsed.period,
            note: resolvedNote,
          },
          requestUid,
        );
        if (
          !isVaultOperationLive({
            mounted: mountedRef.current,
            activeUserId: activeUserIdRef.current,
            requestUserId: requestUid,
            currentGen: saveOpGenRef.current,
            requestGen: opGen,
          })
        ) {
          return;
        }
        const needsFullReload = shouldReloadCloudVaultAfterMutation(
          requestUid,
          syncedCloudUidRef.current,
          inFlightLoadUidRef.current,
        );
        const mapped = fromRemote(saved);
        commitEntries(
          requestUid,
          (current) => [
            mapped,
            ...current.filter((item) => item.secret !== mapped.secret && item.remoteId !== mapped.remoteId),
          ],
          { settleSyncing: !needsFullReload },
        );
        if (needsFullReload) {
          void loadAndSync(requestUid);
        } else {
          setSyncState("synced");
        }
        setFormMsg({ type: "success", text: `已保存「${resolvedName}」并同步到云端` });
      } else {
        const { applied, persisted } = await commitGuestEntries((current) => {
          const existing = current.find((item) => item.secret === parsed.secret);
          const nextItem: LocalTotpEntry = {
            localId: existing?.localId || makeLocalTotpId(),
            name: resolvedName,
            issuer: parsed.issuer || existing?.issuer || "",
            secret: parsed.secret,
            digits: parsed.digits,
            period: parsed.period,
            note: resolvedNote || existing?.note || "",
            updatedAt: new Date().toISOString(),
          };
          return [nextItem, ...current.filter((item) => item.secret !== parsed.secret)];
        });
        if (
          !applied ||
          !isVaultOperationLive({
            mounted: mountedRef.current,
            activeUserId: activeUserIdRef.current,
            requestUserId: null,
            currentGen: saveOpGenRef.current,
            requestGen: opGen,
          })
        ) {
          return;
        }
        if (!persisted) {
          setFormMsg({
            type: "error",
            text: "浏览器本地缓存写入失败（可能处于无痕模式或空间已满），刷新后将不会保留，请登录后同步云端或手动备份密钥",
          });
          return;
        }
        setFormMsg({ type: "success", text: `已保存「${resolvedName}」到本地缓存` });
      }
      setNameInput("");
      setSecretInput("");
      setNoteInput("");
      if (mode === "compact") setShowAddForm(false);
    } catch (err) {
      if (
        isVaultOperationLive({
          mounted: mountedRef.current,
          activeUserId: activeUserIdRef.current,
          requestUserId: requestUid,
          currentGen: saveOpGenRef.current,
          requestGen: opGen,
        })
      ) {
        setFormMsg({ type: "error", text: err instanceof Error ? err.message : "保存失败，请重试" });
      }
    } finally {
      if (mountedRef.current && saveOpGenRef.current === opGen) {
        setSaving(false);
      }
    }
  };

  const handleBatchSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setFormMsg(null);
    const { entries: parsedList, invalidLines } = parseTotpBatch(batchInput);
    if (parsedList.length === 0) {
      setFormMsg({ type: "error", text: "未识别到有效的 2FA 密钥，请检查每行格式" });
      return;
    }

    const requestUid = activeUserIdRef.current;
    saveOpGenRef.current += 1;
    const opGen = saveOpGenRef.current;
    let invalidatedInFlightLoad = false;
    let latestBatchItems: UserTotpEntry[] | null = null;
    let syncedBatchCount = 0;
    let batchGen: number | null = null;
    setSaving(true);
    try {
      const prepared = parsedList.map((item, idx) => ({
        ...item,
        name: item.name || `导入密钥 #${idx + 1}`,
      }));
      if (requestUid !== null) {
        invalidatedInFlightLoad = inFlightLoadUidRef.current === requestUid;
        if (invalidatedInFlightLoad) {
          inFlightLoadUidRef.current = null;
        }
        syncGenRef.current += 1;
        batchGen = syncGenRef.current;
        for (const chunk of chunkTotpSyncBatch(prepared, MAX_TOTP_SYNC_BATCH)) {
          const res = await syncUserTotpEntries(chunk, requestUid);
          if (
            !isVaultOperationLive({
              mounted: mountedRef.current,
              activeUserId: activeUserIdRef.current,
              requestUserId: requestUid,
              currentGen: saveOpGenRef.current,
              requestGen: opGen,
            })
          ) {
            return;
          }
          latestBatchItems = res.items;
          syncedBatchCount += chunk.length;
        }
        if (syncGenRef.current !== batchGen) {
          // Another edit/delete occurred while batch import was in flight; re-fetch
          // authoritative server state instead of overwriting with a stale snapshot.
          void loadAndSync(requestUid);
        } else if (latestBatchItems) {
          const merged = latestBatchItems.map(fromRemote);
          syncedCloudUidRef.current = requestUid;
          inFlightLoadUidRef.current = null;
          commitEntries(requestUid, () => merged);
          setSyncState("synced");
        }
      } else {
        const { applied, persisted } = await commitGuestEntries((current) => {
          const bySecret = new Map(current.map((item) => [item.secret, item]));
          const nowIso = new Date().toISOString();
          for (const item of prepared) {
            const prev = bySecret.get(item.secret);
            bySecret.set(item.secret, {
              localId: prev?.localId || makeLocalTotpId(),
              name: prev?.name || item.name,
              issuer: prev?.issuer || item.issuer,
              secret: item.secret,
              digits: item.digits,
              period: item.period,
              note: prev?.note || item.note,
              updatedAt: nowIso,
            });
          }
          return [...bySecret.values()].sort((a, b) => b.updatedAt.localeCompare(a.updatedAt));
        });
        if (
          !applied ||
          !isVaultOperationLive({
            mounted: mountedRef.current,
            activeUserId: activeUserIdRef.current,
            requestUserId: null,
            currentGen: saveOpGenRef.current,
            requestGen: opGen,
          })
        ) {
          return;
        }
        if (!persisted) {
          setFormMsg({
            type: "error",
            text: "浏览器本地缓存写入失败，批量导入未能持久化；请检查浏览器存储权限或登录后同步至云端",
          });
          return;
        }
      }
      setBatchInput(invalidLines.join("\n"));
      setFormMsg({
        type: "success",
        text: invalidLines.length > 0
          ? `已导入 ${prepared.length} 条密钥，剩余 ${invalidLines.length} 行无效或歧义格式已保留在输入框中供修正`
          : `已成功导入 ${prepared.length} 条 2FA 密钥`,
      });
    } catch (err) {
      if (
        isVaultOperationLive({
          mounted: mountedRef.current,
          activeUserId: activeUserIdRef.current,
          requestUserId: requestUid,
          currentGen: saveOpGenRef.current,
          requestGen: opGen,
        })
      ) {
        if (latestBatchItems && requestUid !== null) {
          if (batchGen === null || syncGenRef.current !== batchGen) {
            void loadAndSync(requestUid);
          } else {
            const merged = latestBatchItems.map(fromRemote);
            syncedCloudUidRef.current = requestUid;
            inFlightLoadUidRef.current = null;
            commitEntries(requestUid, () => merged);
            setSyncState("synced");
          }
        }
        const reason = err instanceof Error ? err.message : "批量导入失败，请重试";
        setFormMsg({
          type: "error",
          text: syncedBatchCount > 0 ? `前 ${syncedBatchCount} 条已导入，后续批次失败：${reason}` : reason,
        });
        if (
          !latestBatchItems &&
          requestUid !== null &&
          shouldReloadCloudVaultAfterMutation(
            requestUid,
            syncedCloudUidRef.current,
            invalidatedInFlightLoad ? requestUid : inFlightLoadUidRef.current,
          )
        ) {
          void loadAndSync(requestUid);
        }
      }
    } finally {
      if (mountedRef.current && saveOpGenRef.current === opGen) {
        setSaving(false);
      }
    }
  };

  const startEdit = (item: LocalTotpEntry) => {
    setEditingId(item.localId);
    setEditName(item.name);
    setEditNote(item.note);
    setEditSecret(item.secret);
    setFormMsg(null);
  };

  const handleSaveEdit = async (item: LocalTotpEntry) => {
    const cleanName = editName.trim().slice(0, 120) || "未命名 2FA";
    const cleanNote = editNote.trim().slice(0, 240);
    const normalizedSecret = normalizeTotpSecret(editSecret);
    if (!normalizedSecret) {
      setFormMsg({ type: "error", text: "2FA 密钥格式无效，仅支持 Base32 字符" });
      return;
    }

    const requestUid = activeUserIdRef.current;
    editOpGenRef.current += 1;
    const opGen = editOpGenRef.current;
    setEditSaving(true);
    setFormMsg(null);
    try {
      if (requestUid !== null && item.remoteId) {
        const updated = await updateUserTotpEntry(
          item.remoteId,
          {
            name: cleanName,
            note: cleanNote,
            ...(normalizedSecret !== item.secret ? { secret: normalizedSecret } : {}),
          },
          requestUid,
        );
        if (
          !isVaultOperationLive({
            mounted: mountedRef.current,
            activeUserId: activeUserIdRef.current,
            requestUserId: requestUid,
            currentGen: editOpGenRef.current,
            requestGen: opGen,
          })
        ) {
          return;
        }
        const needsFullReload = shouldReloadCloudVaultAfterMutation(
          requestUid,
          syncedCloudUidRef.current,
          inFlightLoadUidRef.current,
        );
        const mapped = fromRemote(updated);
        commitEntries(
          requestUid,
          (current) => current.map((row) => (row.localId === item.localId ? mapped : row)),
          { settleSyncing: !needsFullReload },
        );
        if (needsFullReload) {
          void loadAndSync(requestUid);
        }
      } else if (requestUid === null) {
        let duplicateFound = false;
        const { applied, persisted } = await commitGuestEntries((current) => {
          const duplicate = current.some(
            (row) => row.localId !== item.localId && row.secret === normalizedSecret,
          );
          if (duplicate) {
            duplicateFound = true;
            return null;
          }
          return current.map((row) =>
            row.localId === item.localId
              ? { ...row, name: cleanName, note: cleanNote, secret: normalizedSecret, updatedAt: new Date().toISOString() }
              : row,
          );
        });
        if (
          !isVaultOperationLive({
            mounted: mountedRef.current,
            activeUserId: activeUserIdRef.current,
            requestUserId: null,
            currentGen: editOpGenRef.current,
            requestGen: opGen,
          })
        ) {
          return;
        }
        if (duplicateFound) {
          setFormMsg({ type: "error", text: "列表中已存在相同密钥" });
          return;
        }
        if (!applied) return;
        if (!persisted) {
          setFormMsg({ type: "error", text: "本地缓存写入失败，刷新后修改不会保留" });
          return;
        }
      } else {
        const duplicate = entriesRef.current.some(
          (row) => row.localId !== item.localId && row.secret === normalizedSecret,
        );
        if (duplicate) {
          setFormMsg({ type: "error", text: "列表中已存在相同密钥" });
          return;
        }
        const { applied } = commitEntries(requestUid, (current) =>
          current.map((row) =>
            row.localId === item.localId
              ? { ...row, name: cleanName, note: cleanNote, secret: normalizedSecret, updatedAt: new Date().toISOString() }
              : row,
          ),
        );
        if (!applied) return;
      }
      setEditingId(null);
    } catch (err) {
      if (
        isVaultOperationLive({
          mounted: mountedRef.current,
          activeUserId: activeUserIdRef.current,
          requestUserId: requestUid,
          currentGen: editOpGenRef.current,
          requestGen: opGen,
        })
      ) {
        setFormMsg({ type: "error", text: err instanceof Error ? err.message : "修改失败，请重试" });
      }
    } finally {
      if (mountedRef.current && editOpGenRef.current === opGen) {
        setEditSaving(false);
      }
    }
  };

  const handleDelete = async (item: LocalTotpEntry) => {
    if (!window.confirm(`确定删除「${item.name || "该条 2FA"}」吗？删除后请确认你已备份原密钥。`)) {
      return;
    }
    const requestUid = activeUserIdRef.current;
    setFormMsg(null);
    try {
      if (requestUid === null) {
        const { applied, persisted } = await commitGuestEntries((current) =>
          current.filter((row) => row.localId !== item.localId && row.secret !== item.secret),
        );
        if (!applied || !mountedRef.current || activeUserIdRef.current !== null) return;
        if (!persisted) {
          setFormMsg({ type: "error", text: "本地缓存更新失败，刷新后已删除条目可能会恢复" });
        }
        if (editingId === item.localId) setEditingId(null);
        return;
      }
      if (item.remoteId) {
        await deleteUserTotpEntry(item.remoteId, requestUid);
        if (!mountedRef.current || activeUserIdRef.current !== requestUid) return;
      }
      const needsFullReload = shouldReloadCloudVaultAfterMutation(
        requestUid,
        syncedCloudUidRef.current,
        inFlightLoadUidRef.current,
      );
      const { applied } = commitEntries(
        requestUid,
        (current) => current.filter((row) => row.localId !== item.localId),
        { settleSyncing: !needsFullReload },
      );
      if (!applied) return;
      if (needsFullReload) {
        void loadAndSync(requestUid);
      }
      if (editingId === item.localId) setEditingId(null);
    } catch (err) {
      if (mountedRef.current && activeUserIdRef.current === requestUid) {
        setFormMsg({ type: "error", text: err instanceof Error ? err.message : "删除失败，请重试" });
      }
    }
  };

  const filteredEntries = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return entries;
    return entries.filter(
      (item) =>
        item.name.toLowerCase().includes(q) ||
        item.issuer.toLowerCase().includes(q) ||
        item.note.toLowerCase().includes(q),
    );
  }, [entries, query]);

  const showSearch = entries.length > 4 || query.trim().length > 0;
  const syncMessage = resolveSyncMessage(syncState, syncError);

  return (
    <div className="space-y-5">
      {/* Sync status bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-[11px] border border-[color:var(--line)] bg-[color:var(--subtle)] px-4 py-3 text-xs">
        <div className="flex items-center gap-2 text-[color:var(--ink)]">
          {userId !== null ? (
            <>
              <CloudCheck size={17} weight="fill" className={syncState === "error" ? "text-[color:var(--danger)]" : "text-[color:var(--success)]"} />
              <span>{syncMessage}</span>
            </>
          ) : (
            <>
              <DeviceMobile size={17} className="text-[color:var(--muted)]" />
              <span>{authPending ? "正在确认登录状态…" : "未登录 · 仅保存在当前浏览器本地缓存"}</span>
            </>
          )}
        </div>
        <div className="flex items-center gap-2">
          {userId !== null ? (
            <button
              type="button"
              onClick={() => void loadAndSync(userId)}
              disabled={syncState === "syncing"}
              className="inline-flex items-center gap-1 rounded-lg border border-[color:var(--line-strong)] bg-[color:var(--panel)] px-2.5 py-1 font-medium text-[color:var(--ink)] hover:bg-[color:var(--hover)] disabled:opacity-50"
            >
              <ArrowsClockwise size={13} className={syncState === "syncing" ? "animate-spin" : ""} />
              {syncState === "error" ? "重试同步" : "立即同步"}
            </button>
          ) : (
            <button
              type="button"
              onClick={() => setShowLoginModal(true)}
              className="inline-flex items-center gap-1 rounded-lg bg-[color:var(--ink)] px-3 py-1 font-medium text-[color:var(--paper)] hover:opacity-90"
            >
              登录以同步云端
            </button>
          )}
          {mode === "page" && userId !== null ? (
            <Link
              href="/account#account-2fa"
              className="rounded-lg border border-[color:var(--line)] bg-[color:var(--panel)] px-2.5 py-1 font-medium text-[color:var(--muted)] hover:text-[color:var(--ink)]"
            >
              个人中心查看
            </Link>
          ) : null}
          {mode === "compact" ? (
            <>
              <button
                type="button"
                onClick={() => setShowAddForm((prev) => !prev)}
                className="inline-flex items-center gap-1 rounded-lg border border-[color:var(--line-strong)] bg-[color:var(--panel)] px-2.5 py-1 font-medium text-[color:var(--ink)] hover:bg-[color:var(--hover)]"
              >
                {showAddForm ? <X size={13} /> : <Plus size={13} />}
                {showAddForm ? "收起添加" : "新增 2FA"}
              </button>
              <Link
                href="/tools/2fa"
                className="rounded-lg border border-[color:var(--line)] bg-[color:var(--panel)] px-2.5 py-1 font-medium text-[color:var(--muted)] hover:text-[color:var(--ink)]"
              >
                打开完整工具 →
              </Link>
            </>
          ) : null}
        </div>
      </div>

      {/* Explicit one-click import prompt for guest entries saved before login */}
      {userId !== null && guestEntriesAvailable.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-[11px] border border-[color:var(--line-strong)] bg-[color:var(--panel)] px-4 py-3 text-xs">
          <span className="text-[color:var(--ink)]">
            检测到本机浏览器缓存中有 <strong>{guestEntriesAvailable.length}</strong> 条未登录时保存的 2FA 密钥，是否导入当前账号云端？
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={importingGuest}
              onClick={() => void handleImportGuestToCloud()}
              className="button-primary !min-h-8 !px-3 text-xs disabled:opacity-50"
            >
              {importingGuest ? "导入中…" : "导入到当前账号云端"}
            </button>
            <button
              type="button"
              disabled={importingGuest}
              onClick={handleClearGuestCache}
              className="button-secondary !min-h-8 !px-3 text-xs disabled:opacity-50"
            >
              清空访客缓存
            </button>
          </div>
        </div>
      )}

      {/* Add / Batch import panel */}
      {showAddForm && (
        <section className="rounded-[12px] border border-[color:var(--line)] bg-[color:var(--panel)] p-4 sm:p-5">
          {mode === "page" && (
            <div className="mb-4 flex flex-wrap items-center border-b border-[color:var(--line)] pb-3">
              <div className="totp-mode-tabs sliding-group inline-flex items-center gap-1 rounded-xl bg-[color:var(--subtle)] p-1" role="group" aria-label="添加方式">
                <SlidingThumb activeKey={inputMode} className="rounded-lg" />
                <button
                  type="button"
                  aria-pressed={inputMode === "single"}
                  onClick={() => {
                    setInputMode("single");
                    setFormMsg(null);
                  }}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                    inputMode === "single"
                      ? "bg-[color:var(--ink)] text-[color:var(--paper)]"
                      : "text-[color:var(--muted)] hover:text-[color:var(--ink)]"
                  }`}
                >
                  <Plus size={14} /> 单条添加
                </button>
                <button
                  type="button"
                  aria-pressed={inputMode === "batch"}
                  onClick={() => {
                    setInputMode("batch");
                    setFormMsg(null);
                  }}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                    inputMode === "batch"
                      ? "bg-[color:var(--ink)] text-[color:var(--paper)]"
                      : "text-[color:var(--muted)] hover:text-[color:var(--ink)]"
                  }`}
                >
                  <UploadSimple size={14} /> 批量导入
                </button>
              </div>
            </div>
          )}

          {inputMode === "single" || mode === "compact" ? (
            <form onSubmit={handleSingleSubmit}>
              <fieldset disabled={saving || authPending} className="grid gap-3 sm:grid-cols-12">
              <label className="grid gap-1 text-xs font-medium text-[color:var(--muted)] sm:col-span-4">
                <span>名称</span>
                <input
                  type="text"
                  maxLength={120}
                  value={nameInput}
                  onChange={(e) => setNameInput(e.target.value)}
                  placeholder="例如：OpenAI 主号 / GitHub"
                  className="field text-sm"
                />
              </label>
              <label className="grid gap-1 text-xs font-medium text-[color:var(--muted)] sm:col-span-5">
                <span>2FA 密钥（Base32 或 otpauth://）</span>
                <input
                  type="text"
                  required
                  value={secretInput}
                  onChange={(e) => setSecretInput(e.target.value)}
                  placeholder="JBSW Y3DP EHPK 3PXP"
                  className="field mono text-sm"
                />
              </label>
              <div className="flex items-end sm:col-span-3">
                <button
                  type="submit"
                  disabled={saving}
                  className="button-primary tactile w-full justify-center text-sm disabled:opacity-50"
                >
                  <Key size={15} />
                  {saving ? "保存中…" : "获取并保存"}
                </button>
              </div>
              {mode === "page" && (
                <label className="grid gap-1 text-xs font-medium text-[color:var(--muted)] sm:col-span-12">
                  <span>备注（选填）</span>
                  <input
                    type="text"
                    maxLength={240}
                    value={noteInput}
                    onChange={(e) => setNoteInput(e.target.value)}
                    placeholder="可记录绑定的邮箱或账号用途"
                    className="field text-sm"
                  />
                </label>
              )}
              </fieldset>
            </form>
          ) : (
            <form onSubmit={handleBatchSubmit}>
              <fieldset disabled={saving || authPending} className="space-y-3">
              <label className="grid gap-1.5 text-xs font-medium text-[color:var(--muted)]">
                <span>每行一条：支持纯密钥、名称|密钥、otpauth:// 链接，或 UID|密码|2FA密钥|邮箱...</span>
                <textarea
                  rows={5}
                  value={batchInput}
                  onChange={(e) => setBatchInput(e.target.value)}
                  placeholder={"OpenAI 主号|JBSWY3DPEHPK3PXP\n1000881234|password|MFRGGZDFMZTWQ2LK|mail@outlook.com"}
                  className="field mono resize-y text-sm"
                />
              </label>
              <button
                type="submit"
                disabled={saving}
                className="button-primary tactile text-sm disabled:opacity-50"
              >
                <UploadSimple size={15} />
                {saving ? "导入中…" : "批量解析并保存"}
              </button>
              </fieldset>
            </form>
          )}
        </section>
      )}

      {formMsg && (
        <div
          role={formMsg.type === "error" ? "alert" : "status"}
          className={`flex items-center gap-2 rounded-[10px] border px-3.5 py-2.5 text-xs font-medium ${
            formMsg.type === "success"
              ? "border-[color:var(--success)]/30 bg-[color:var(--success-soft)] text-[color:var(--success)]"
              : "border-[color:var(--danger)]/30 bg-[color:var(--danger-soft)] text-[color:var(--danger)]"
          }`}
        >
          {formMsg.type === "success" ? <Check size={15} weight="bold" /> : <WarningCircle size={15} weight="fill" />}
          <span>{formMsg.text}</span>
        </div>
      )}

      {/* Search filter stays mounted whenever query is non-empty so user can always clear it */}
      {showSearch && (
        <div className="relative">
          <MagnifyingGlass size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[color:var(--muted)]" />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={`搜索已保存的 ${entries.length} 条 2FA 名称或备注…`}
            className="field pl-9 text-sm"
          />
        </div>
      )}

      {/* Entries list */}
      {filteredEntries.length === 0 ? (
        <div className="rounded-[12px] border border-dashed border-[color:var(--line-strong)] bg-[color:var(--panel)] p-6 text-center text-sm text-[color:var(--muted)]">
          {entries.length === 0
            ? "尚未保存任何 2FA 密钥。在上方填写名称与密钥后即可实时生成动态验证码。"
            : "没有匹配该关键词的 2FA 条目。"}
        </div>
      ) : (
        <div className={`grid gap-3 ${mode === "page" ? "sm:grid-cols-2" : "grid-cols-1"}`}>
          {filteredEntries.map((item) => {
            const rawCode = codes[item.localId] || "------";
            const period = item.period || 30;
            const remaining = totpRemainingSeconds(period, nowMs);
            const progressPct = Math.max(0, Math.min(100, (remaining / period) * 100));
            const expiringSoon = remaining <= 5;
            const isEditing = editingId === item.localId;
            const isRevealed = Boolean(revealedIds[item.localId]);

            return (
              <article
                key={item.localId}
                className="flex flex-col justify-between gap-3 rounded-[12px] border border-[color:var(--line)] bg-[color:var(--panel)] p-4 transition hover:border-[color:var(--line-strong)]"
              >
                {isEditing ? (
                  <div className="space-y-2.5">
                    <fieldset disabled={editSaving} className="space-y-2.5">
                    <label className="grid gap-1 text-xs text-[color:var(--muted)]">
                      <span>名称</span>
                      <input
                        type="text"
                        maxLength={120}
                        value={editName}
                        onChange={(e) => setEditName(e.target.value)}
                        className="field text-sm"
                      />
                    </label>
                    <label className="grid gap-1 text-xs text-[color:var(--muted)]">
                      <span>2FA 密钥</span>
                      <input
                        type="text"
                        value={editSecret}
                        onChange={(e) => setEditSecret(e.target.value)}
                        className="field mono text-xs"
                      />
                    </label>
                    <label className="grid gap-1 text-xs text-[color:var(--muted)]">
                      <span>备注</span>
                      <input
                        type="text"
                        maxLength={240}
                        value={editNote}
                        onChange={(e) => setEditNote(e.target.value)}
                        className="field text-xs"
                      />
                    </label>
                    </fieldset>
                    <div className="flex items-center justify-end gap-2 pt-1">
                      <button
                        type="button"
                        disabled={editSaving}
                        onClick={() => setEditingId(null)}
                        className="button-secondary px-3 py-1.5 text-xs disabled:opacity-50"
                      >
                        取消
                      </button>
                      <button
                        type="button"
                        disabled={editSaving}
                        onClick={() => void handleSaveEdit(item)}
                        className="button-primary px-3 py-1.5 text-xs disabled:opacity-50"
                      >
                        {editSaving ? "保存中…" : "保存修改"}
                      </button>
                    </div>
                  </div>
                ) : (
                  <>
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <h3 className="truncate text-sm font-semibold text-[color:var(--ink)]">
                            {item.name || "未命名 2FA"}
                          </h3>
                          {item.issuer ? (
                            <span className="rounded bg-[color:var(--subtle)] px-1.5 py-0.5 text-[11px] text-[color:var(--muted)]">
                              {item.issuer}
                            </span>
                          ) : null}
                        </div>
                        {item.note ? (
                          <p className="mt-0.5 truncate text-xs text-[color:var(--muted)]">{item.note}</p>
                        ) : null}
                      </div>
                      <div className="flex shrink-0 items-center gap-1">
                        <button
                          type="button"
                          onClick={() =>
                            setRevealedIds((prev) => ({ ...prev, [item.localId]: !prev[item.localId] }))
                          }
                          title={isRevealed ? "隐藏密钥" : "查看密钥"}
                          aria-label={isRevealed ? "隐藏密钥" : "查看密钥"}
                          className="icon-bloom grid h-8 w-8 place-items-center rounded-full text-[color:var(--muted)] hover:text-[color:var(--ink)]"
                        >
                          {isRevealed ? <EyeSlash size={15} /> : <Eye size={15} />}
                        </button>
                        <button
                          type="button"
                          disabled={editSaving || saving}
                          onClick={() => startEdit(item)}
                          title="编辑名称或密钥"
                          aria-label="编辑名称或密钥"
                          className="icon-bloom grid h-8 w-8 place-items-center rounded-full text-[color:var(--muted)] hover:text-[color:var(--ink)] disabled:opacity-40"
                        >
                          <PencilSimple size={15} />
                        </button>
                        <button
                          type="button"
                          disabled={editSaving || saving}
                          onClick={() => void handleDelete(item)}
                          title="删除"
                          aria-label="删除"
                          className="icon-bloom grid h-8 w-8 place-items-center rounded-full text-[color:var(--muted)] hover:text-[color:var(--danger)] disabled:opacity-40"
                        >
                          <Trash size={15} />
                        </button>
                      </div>
                    </div>

                    <div className="flex items-center justify-between gap-3">
                      <button
                        type="button"
                        onClick={() => void handleCopy(item.localId, rawCode)}
                        title="点击复制验证码"
                        data-copied={copiedId === item.localId ? "true" : undefined}
                        className="copy-wash !min-w-0 !justify-start group inline-flex items-center gap-2.5 rounded-xl px-2 py-1 text-left hover:bg-[color:var(--subtle)]"
                      >
                        <span
                          className={`copy-wash-label mono text-2xl font-bold tracking-[0.08em] sm:text-[26px] ${
                            expiringSoon ? "text-[color:var(--danger)]" : "text-[color:var(--ink)]"
                          }`}
                        >
                          {formatTotpCode(rawCode)}
                        </span>
                        <span className="copy-wash-icon inline-flex min-w-[66px] items-center justify-center gap-1 rounded-md border border-[color:var(--line)] bg-[color:var(--paper)] px-2 py-0.5 text-[11px] font-medium text-[color:var(--muted)] group-hover:border-[color:var(--line-strong)] group-hover:text-[color:var(--ink)]">
                          {copiedId === item.localId ? (
                            <>
                              <Check size={12} weight="bold" className="text-[color:var(--success)]" /> 已复制
                            </>
                          ) : (
                            <>
                              <Copy size={12} /> 复制
                            </>
                          )}
                        </span>
                      </button>

                      <span
                        className={`mono shrink-0 text-xs font-semibold ${
                          expiringSoon ? "text-[color:var(--danger)]" : "text-[color:var(--muted)]"
                        }`}
                      >
                        {remaining}s
                      </span>
                    </div>

                    <div className="h-1 w-full overflow-hidden rounded-full bg-[color:var(--subtle)]">
                      <div
                        className="totp-progress-bar"
                        style={{
                          transform: `scaleX(${Math.max(0, Math.min(1, progressPct / 100))})`,
                          backgroundColor: expiringSoon ? "var(--danger, #dc2626)" : "var(--ink)",
                        }}
                      />
                    </div>

                    {isRevealed && (
                      <div className="flex items-center justify-between gap-2 rounded-lg border border-[color:var(--line)] bg-[color:var(--subtle)] px-2.5 py-1.5 text-xs">
                        <code className="mono break-all text-[color:var(--ink)]">{item.secret}</code>
                        <button
                          type="button"
                          onClick={() => void handleCopy(`${item.localId}-secret`, item.secret)}
                          className="shrink-0 text-[11px] font-medium text-[color:var(--muted)] hover:text-[color:var(--ink)]"
                        >
                          {copiedId === `${item.localId}-secret` ? "已复制" : "复制密钥"}
                        </button>
                      </div>
                    )}
                    {!isRevealed && mode === "page" && (
                      <p className="mono text-[11px] text-[color:var(--muted)]">{maskTotpSecret(item.secret)}</p>
                    )}
                  </>
                )}
              </article>
            );
          })}
        </div>
      )}

      {mode === "page" && (
        <section className="rounded-[12px] border border-[color:var(--line)] bg-[color:var(--panel)] p-4 text-xs leading-6 text-[color:var(--muted)] sm:p-5">
          <h2 className="text-sm font-semibold text-[color:var(--ink)]">说明与安全提示</h2>
          <ul className="mt-2 space-y-1">
            <li>• 动态验证码由浏览器本地按标准 TOTP（RFC 6238，SHA-1，30 秒周期）实时计算，不经过第三方外部验证站点。</li>
            <li>• 未登录时数据仅保存在当前浏览器的本地缓存中；登录后需点击上方「导入到当前账号云端」并确认提示成功，才会将访客密钥加密备份至个人云端（服务端 AES-256-GCM 加密存储），随后可在「个人中心」随时查看。</li>
            <li>• 请务必另行备份原始 2FA 密钥或恢复码，防止清空浏览器缓存造成丢失。</li>
          </ul>
        </section>
      )}

      <LoginModal
        isOpen={showLoginModal}
        onClose={() => setShowLoginModal(false)}
        onSuccess={(next) => {
          authSessionGenRef.current += 1;
          authReqGenRef.current += 1;
          authPendingRef.current = false;
          activeUserIdRef.current = next.authenticated && next.user ? next.user.id : null;
          setSession(next);
          setShowLoginModal(false);
        }}
      />
    </div>
  );
}
