"use client";

import React, { useEffect, useState, useRef } from "react";
import Link from "next/link";
import QRCode from "qrcode";
import {
  ArrowRight,
  ArrowSquareOut,
  Bell,
  Check,
  CheckCircle,
  ChatCircleDots,
  Copy,
  Envelope,
  Gift,
  Key,
  LockKey,
  SignOut,
  Sparkle,
  Ticket,
  User,
  WarningCircle,
  QrCode,
  SlidersHorizontal,
  Lightning,
} from "@phosphor-icons/react";
import type {
  UserProfileResponse,
  UserBotBinding,
  QQBotBindingStartResponse,
  ShopCoupon,
  UserShopItem,
  UserRelayItem,
} from "@/lib/types";
import {
  AUTH_SWITCH_EVENT,
  AUTH_EPOCH_STORAGE_KEY,
  fetchUserProfile,
  logout,
  startQQBotBinding,
  checkQQBotBinding,
  updateQQNotificationPreferences,
  unbindQQBot,
  bindCurrentLoggedInQQ,
  fetchUserCoupons,
  fetchUserShops,
  fetchUserRelays,
  redeemCoupon,
  setAccountPassword,
} from "@/lib/auth-client";
import { validatePasswordConfirmation } from "@/lib/password-policy";
import { LoginModal } from "@/components/login-modal";
import { TotpVault } from "@/components/totp-vault";
import { AccountSelfServiceSections } from "@/components/account-selfservice-sections";
import { handleShopOutboundAuxClick, handleShopOutboundClick } from "@/components/shop-risk-modal";
import {
  migrateAnonymousWatchlistToCloudDetailed,
  readAnonymousWatchlist,
  WATCHLIST_EVENT,
  type WatchlistMigrationResult,
} from "@/components/watch-button";
import { TOTP_TOOL_PATH, WATCHLIST_PATH } from "@/lib/mobile-tabbar";

export function formatAccountMigrationNotice(
  result: WatchlistMigrationResult
): { type: "success" | "warning"; text: string } | null {
  if (result.error) {
    return {
      type: "warning",
      text: "本地暂存的关注商品暂时无法自动同步，仍保留在当前浏览器中，请前往关注清单查看或稍后刷新重试。",
    };
  }
  if (result.attempted <= 0) return null;
  if (result.failed > 0 && result.succeeded > 0) {
    return {
      type: "warning",
      text: `已同步 ${result.succeeded} 项本地关注至云端，另有 ${result.failed} 项未同步（已保留在当前浏览器中）。`,
    };
  }
  if (result.failed > 0) {
    return {
      type: "warning",
      text: `本机 ${result.failed} 项关注同步失败（已保留在当前浏览器中），请前往关注清单重试。`,
    };
  }
  return {
    type: "success",
    text: `已将本机暂存的 ${result.succeeded} 项关注同步至云端。`,
  };
}

export type AccountMigrationNotice = { type: "success" | "warning"; text: string };

/**
 * Advance migration notice state: new notices replace previous ones; a clean
 * zero-pending check clears stale warning notices while keeping a prior
 * success banner intact across ordinary profile refreshes.
 */
export function nextAccountMigrationNotice(
  prev: AccountMigrationNotice | null,
  result: WatchlistMigrationResult
): AccountMigrationNotice | null {
  const next = formatAccountMigrationNotice(result);
  if (next) return next;
  return prev?.type === "warning" ? null : prev;
}

export function AccountClient() {
  const [loading, setLoading] = useState(true);
  const [profile, setProfile] = useState<UserProfileResponse | null>(null);
  const [showLoginModal, setShowLoginModal] = useState(false);
  const [localWatchCount, setLocalWatchCount] = useState(0);

  useEffect(() => {
    const syncLocalWatchCount = () => {
      const count = readAnonymousWatchlist().length;
      setLocalWatchCount(count);
      if (count === 0) {
        setMigrationNotice((prev) => (prev?.type === "warning" ? null : prev));
      }
    };
    syncLocalWatchCount();
    window.addEventListener(WATCHLIST_EVENT, syncLocalWatchCount);
    window.addEventListener("storage", syncLocalWatchCount);
    return () => {
      window.removeEventListener(WATCHLIST_EVENT, syncLocalWatchCount);
      window.removeEventListener("storage", syncLocalWatchCount);
    };
  }, []);

  // Coupon wallet states
  const [coupons, setCoupons] = useState<ShopCoupon[]>([]);
  const [couponsLoading, setCouponsLoading] = useState(false);

  // Merchant / Relay self-service states
  const [myShops, setMyShops] = useState<UserShopItem[]>([]);
  const [myRelays, setMyRelays] = useState<UserRelayItem[]>([]);
  const [selfServiceLoading, setSelfServiceLoading] = useState(false);
  const [redeemCode, setRedeemCode] = useState("");
  const [redeemLoading, setRedeemLoading] = useState(false);
  const [redeemMsg, setRedeemMsg] = useState<{ type: "success" | "error"; text: string } | null>(null);
  const [copiedCode, setCopiedCode] = useState<string | null>(null);
  const [copyFailedCode, setCopyFailedCode] = useState<string | null>(null);

  // Binding states
  const [bindSession, setBindSession] = useState<QQBotBindingStartResponse | null>(null);
  const [qrDataUrl, setQrDataUrl] = useState<string | null>(null);
  const [qrError, setQrError] = useState(false);
  const [bindStarting, setBindStarting] = useState(false);
  const [bindError, setBindError] = useState<string | null>(null);
  const [bindSuccess, setBindSuccess] = useState<string | null>(null);
  const [migrationNotice, setMigrationNotice] = useState<AccountMigrationNotice | null>(null);
  const [prefSaving, setPrefSaving] = useState(false);

  // Login password (account security) states
  const [showPasswordForm, setShowPasswordForm] = useState(false);
  const [pwCurrent, setPwCurrent] = useState("");
  const [pwNew, setPwNew] = useState("");
  const [pwConfirm, setPwConfirm] = useState("");
  const [pwSaving, setPwSaving] = useState(false);
  const [pwMsg, setPwMsg] = useState<{ type: "success" | "error"; text: string } | null>(null);

  const pollTimerRef = useRef<NodeJS.Timeout | null>(null);
  const authEpochRef = useRef(0);
  const profileReqGenRef = useRef(0);
  const selfServiceLoadGenRef = useRef(0);
  const shopsReqGenRef = useRef(0);
  const relaysReqGenRef = useRef(0);
  const shopsInFlightRef = useRef(false);
  const relaysInFlightRef = useRef(false);
  const [shopsError, setShopsError] = useState<string | null>(null);
  const [relaysError, setRelaysError] = useState<string | null>(null);

  const reloadShops = () => {
    const epoch = authEpochRef.current;
    shopsReqGenRef.current += 1;
    const shopsGen = shopsReqGenRef.current;
    shopsInFlightRef.current = true;
    setShopsError(null);
    return fetchUserShops()
      .then((res) => {
        if (authEpochRef.current !== epoch || shopsReqGenRef.current !== shopsGen) return;
        setMyShops(res.items || []);
        setShopsError(null);
      })
      .catch(() => {
        if (authEpochRef.current !== epoch || shopsReqGenRef.current !== shopsGen) return;
        setShopsError("我的店铺");
      })
      .finally(() => {
        if (authEpochRef.current === epoch && shopsReqGenRef.current === shopsGen) {
          shopsInFlightRef.current = false;
        }
      });
  };

  const reloadRelays = () => {
    const epoch = authEpochRef.current;
    relaysReqGenRef.current += 1;
    const relaysGen = relaysReqGenRef.current;
    relaysInFlightRef.current = true;
    setRelaysError(null);
    return fetchUserRelays()
      .then((res) => {
        if (authEpochRef.current !== epoch || relaysReqGenRef.current !== relaysGen) return;
        setMyRelays(res.items || []);
        setRelaysError(null);
      })
      .catch(() => {
        if (authEpochRef.current !== epoch || relaysReqGenRef.current !== relaysGen) return;
        setRelaysError("我的中转站");
      })
      .finally(() => {
        if (authEpochRef.current === epoch && relaysReqGenRef.current === relaysGen) {
          relaysInFlightRef.current = false;
        }
      });
  };

  const loadSelfService = () => {
    const epoch = authEpochRef.current;
    selfServiceLoadGenRef.current += 1;
    const loadGen = selfServiceLoadGenRef.current;
    setSelfServiceLoading(true);
    Promise.allSettled([reloadShops(), reloadRelays()]).finally(() => {
      if (authEpochRef.current === epoch && selfServiceLoadGenRef.current === loadGen) {
        setSelfServiceLoading(false);
      }
    });
  };

  const loadData = async () => {
    const epoch = authEpochRef.current;
    profileReqGenRef.current += 1;
    const reqGen = profileReqGenRef.current;
    setLoading(true);
    try {
      const data = await fetchUserProfile();
      if (authEpochRef.current !== epoch || profileReqGenRef.current !== reqGen) return;
      setProfile(data);
      if (data?.user) {
        void migrateAnonymousWatchlistToCloudDetailed(data.user.id).then((res) => {
          if (authEpochRef.current === epoch) {
            setMigrationNotice((prev) => nextAccountMigrationNotice(prev, res));
          }
        });
        fetchUserCoupons()
          .then((res) => {
            if (authEpochRef.current === epoch && profileReqGenRef.current === reqGen) {
              setCoupons(res.items || []);
            }
          })
          .catch(() => {
            if (authEpochRef.current === epoch && profileReqGenRef.current === reqGen) {
              setCoupons([]);
            }
          });
        loadSelfService();
      }
    } catch {
      if (authEpochRef.current !== epoch || profileReqGenRef.current !== reqGen) return;
      setProfile(null);
      setCoupons([]);
      setMyShops([]);
      setMyRelays([]);
      setShopsError(null);
      setRelaysError(null);
    } finally {
      if (authEpochRef.current === epoch && profileReqGenRef.current === reqGen) {
        setLoading(false);
      }
    }
  };

  useEffect(() => {
    void loadData();
    const handleAuthShift = () => {
      // Immediately invalidate all in-flight operations and clear all account-private UI state
      // on login/logout or cross-tab account switch, then reload the current authenticated session.
      authEpochRef.current += 1;
      selfServiceLoadGenRef.current += 1;
      shopsReqGenRef.current += 1;
      relaysReqGenRef.current += 1;
      shopsInFlightRef.current = false;
      relaysInFlightRef.current = false;
      setProfile(null);
      setCoupons([]);
      setMyShops([]);
      setMyRelays([]);
      setShopsError(null);
      setRelaysError(null);
      setSelfServiceLoading(false);
      setBindSession(null);
      setQrDataUrl(null);
      setBindStarting(false);
      setBindError(null);
      setBindSuccess(null);
      setMigrationNotice(null);
      setPrefSaving(false);
      setShowPasswordForm(false);
      setPwCurrent("");
      setPwNew("");
      setPwConfirm("");
      setPwSaving(false);
      setPwMsg(null);
      setRedeemCode("");
      setRedeemLoading(false);
      setRedeemMsg(null);
      void loadData();
    };
    const handleStorage = (event: StorageEvent) => {
      if (event.key === AUTH_EPOCH_STORAGE_KEY) {
        handleAuthShift();
      }
    };
    window.addEventListener(AUTH_SWITCH_EVENT, handleAuthShift);
    window.addEventListener("storage", handleStorage);
    return () => {
      window.removeEventListener(AUTH_SWITCH_EVENT, handleAuthShift);
      window.removeEventListener("storage", handleStorage);
    };
  }, []);

  // Generate QR Code data URL when session starts
  useEffect(() => {
    setQrError(false);
    if (!bindSession?.qrcode_url) {
      setQrDataUrl(null);
      return;
    }
    let cancelled = false;
    QRCode.toDataURL(bindSession.qrcode_url, {
      width: 240,
      margin: 1,
      color: {
        dark: "#171914",
        light: "#ffffff",
      },
    })
      .then((url) => {
        if (!cancelled) setQrDataUrl(url);
      })
      .catch((err) => {
        console.error("Failed to render QR Code:", err);
        if (!cancelled) setQrError(true);
      });
    return () => {
      cancelled = true;
    };
  }, [bindSession?.qrcode_url]);

  // Poll binding session. Polling is sequential (no overlapping requests) and
  // ignores responses once the session has been replaced or cleared, so an old
  // EXPIRED/BOUND reply can never wipe a freshly created session.
  useEffect(() => {
    if (!bindSession) return;

    let cancelled = false;
    const sessionId = bindSession.session_id;
    let timer: ReturnType<typeof setTimeout> | null = null;

    const poll = async () => {
      try {
        const res = await checkQQBotBinding(sessionId);
        if (cancelled) return;
        if (res.status === "BOUND") {
          setBindSession(null);
          setBindSuccess("🎉 恭喜！手机 QQ 扫码绑定成功！已为您开启价格变动通知。");
          loadData();
          return;
        }
        if (res.status === "EXPIRED") {
          setBindError("二维码已过期，请重新点击刷新");
          setBindSession(null);
          return;
        }
      } catch {
        // transient error, continue polling
      }
      if (!cancelled) {
        timer = setTimeout(poll, 2000);
      }
    };

    timer = setTimeout(poll, 2000);
    pollTimerRef.current = timer;
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
      if (pollTimerRef.current === timer) pollTimerRef.current = null;
    };
  }, [bindSession]);

  const handleLogout = async () => {
    try {
      await logout();
      window.location.href = "/";
    } catch {
      window.location.reload();
    }
  };

  const handleStartBind = async () => {
    const epoch = authEpochRef.current;
    setBindStarting(true);
    setBindError(null);
    setBindSuccess(null);
    try {
      const session = await startQQBotBinding();
      if (authEpochRef.current !== epoch) return;
      setBindSession(session);
    } catch (err: any) {
      if (authEpochRef.current !== epoch) return;
      setBindError(err.message || "生成二维码失败");
    } finally {
      if (authEpochRef.current === epoch) setBindStarting(false);
    }
  };

  const handleBindCurrentQQ = async () => {
    const epoch = authEpochRef.current;
    setBindStarting(true);
    setBindError(null);
    setBindSuccess(null);
    try {
      const res = await bindCurrentLoggedInQQ();
      if (authEpochRef.current !== epoch) return;
      if (res.success) {
        // Switching binding method must stop the hidden QR session, otherwise
        // it keeps polling and can report EXPIRED after this binding succeeded.
        setBindSession(null);
        setBindSuccess("🎉 已成功一键绑定您当前登录的 QQ！");
        loadData();
      }
    } catch (err: any) {
      if (authEpochRef.current !== epoch) return;
      setBindError(err.message || "绑定失败");
    } finally {
      if (authEpochRef.current === epoch) setBindStarting(false);
    }
  };

  const handleTogglePref = async (field: "notify_price_drop" | "notify_price_hike" | "is_active", currentVal: boolean) => {
    if (!profile?.qq_bot_binding || prefSaving) return;
    const epoch = authEpochRef.current;
    setPrefSaving(true);
    try {
      const updated = await updateQQNotificationPreferences({
        [field]: !currentVal,
      });
      if (authEpochRef.current !== epoch) return;
      setProfile((prev) => (prev ? { ...prev, qq_bot_binding: updated } : null));
    } catch (err: any) {
      if (authEpochRef.current !== epoch) return;
      alert(err.message || "更新设置失败");
    } finally {
      if (authEpochRef.current === epoch) setPrefSaving(false);
    }
  };

  const handleUnbind = async () => {
    if (!confirm("确定要解绑 QQ 机器人吗？解绑后将无法收到价格变动推送。")) return;
    const epoch = authEpochRef.current;
    try {
      await unbindQQBot();
      if (authEpochRef.current !== epoch) return;
      setBindSuccess("已成功解绑 QQ 机器人");
      loadData();
    } catch (err: any) {
      if (authEpochRef.current !== epoch) return;
      alert(err.message || "解绑失败");
    }
  };

  const resetPasswordForm = () => {
    setShowPasswordForm(false);
    setPwCurrent("");
    setPwNew("");
    setPwConfirm("");
    setPwMsg(null);
  };

  const handleSavePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    const epoch = authEpochRef.current;
    const hasPassword = Boolean(profile?.user?.has_password);
    if (hasPassword && !pwCurrent) {
      setPwMsg({ type: "error", text: "请输入当前密码" });
      return;
    }
    const policyError = validatePasswordConfirmation(pwNew, pwConfirm);
    if (policyError) {
      setPwMsg({ type: "error", text: policyError });
      return;
    }
    setPwSaving(true);
    setPwMsg(null);
    try {
      const result = await setAccountPassword(
        hasPassword
          ? { password: pwNew, current_password: pwCurrent }
          : { password: pwNew }
      );
      if (authEpochRef.current !== epoch) return;
      if (result.success) {
        setPwMsg({ type: "success", text: result.message });
        setPwCurrent("");
        setPwNew("");
        setPwConfirm("");
        // Collapse the form; the success banner stays visible below the grid.
        setShowPasswordForm(false);
        // Refresh has_password (and keep the success banner from the form).
        const data = await fetchUserProfile();
        if (authEpochRef.current !== epoch) return;
        setProfile(data);
      } else {
        setPwMsg({ type: "error", text: result.message });
      }
    } catch (err: any) {
      if (authEpochRef.current !== epoch) return;
      setPwMsg({ type: "error", text: err.message || "密码保存失败，请稍后重试" });
    } finally {
      if (authEpochRef.current === epoch) setPwSaving(false);
    }
  };

  const handleRedeem = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = redeemCode.trim();
    if (!trimmed) return;
    const epoch = authEpochRef.current;
    setRedeemLoading(true);
    setRedeemMsg(null);
    let redeemed = false;
    try {
      const res = await redeemCoupon(trimmed);
      if (authEpochRef.current !== epoch) return;
      if (res.success) {
        redeemed = true;
        setRedeemMsg({ type: "success", text: res.message });
        setRedeemCode("");
        // Card-pack refresh is a separate concern: a failure here must not
        // turn a successful redemption into an error (the coupon and quota
        // are already allocated server-side).
        try {
          const updated = await fetchUserCoupons();
          if (authEpochRef.current !== epoch) return;
          setCoupons(updated.items || []);
        } catch {
          if (authEpochRef.current !== epoch) return;
          setRedeemMsg({
            type: "success",
            text: `${res.message}（卡包刷新失败，请手动刷新页面查看）`,
          });
        }
      } else {
        setRedeemMsg({ type: "error", text: res.message });
      }
    } catch (err: any) {
      if (authEpochRef.current !== epoch) return;
      if (!redeemed) {
        setRedeemMsg({ type: "error", text: err.message || "兑换失败，请稍后重试" });
      }
    } finally {
      if (authEpochRef.current === epoch) setRedeemLoading(false);
    }
  };

  const handleCopy = async (code: string) => {
    try {
      // Clipboard write can reject (permissions, insecure context); only
      // report success once it actually resolved.
      await navigator.clipboard.writeText(code);
      setCopiedCode(code);
      setCopyFailedCode(null);
      setTimeout(() => setCopiedCode(null), 2500);
    } catch {
      setCopyFailedCode(code);
      setTimeout(() => setCopyFailedCode(null), 4000);
    }
  };

  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center py-20 text-[color:var(--muted)]">
        <div className="w-8 h-8 border-2 border-[color:var(--ink)] border-t-transparent rounded-full animate-spin mb-4" />
        <p className="text-sm font-medium">正在读取账户信息...</p>
      </div>
    );
  }

  if (!profile) {
    return (
      <div className="max-w-xl mx-auto space-y-4 py-4">
        <section className="surface-panel p-6 sm:p-8 text-center">
          <div className="w-14 h-14 rounded-2xl bg-[color:var(--subtle)] border border-[color:var(--line)] flex items-center justify-center mx-auto mb-4 text-[color:var(--ink)]">
            <User size={28} aria-hidden="true" />
          </div>
          <h2 className="text-xl sm:text-2xl font-bold text-[color:var(--ink)] mb-2">登录账号</h2>
          <p className="text-[color:var(--muted)] text-sm mb-6 leading-relaxed max-w-md mx-auto">
            登录后同步关注清单与 2FA 验证码，并开启 QQ 机器人降价推送。
          </p>
          <button
            type="button"
            onClick={() => setShowLoginModal(true)}
            className="button-primary tactile px-6 py-3 rounded-xl text-sm font-semibold inline-flex items-center gap-2"
          >
            <User size={18} aria-hidden="true" />
            <span>立即登录 / 注册</span>
          </button>
        </section>

        <section aria-label="免登录本地工具" className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <Link
            href={WATCHLIST_PATH}
            prefetch={false}
            className="surface-panel tactile flex items-center justify-between gap-3 p-4 hover:border-[color:var(--ink)] transition"
          >
            <span className="flex items-center gap-3 min-w-0">
              <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-[color:var(--subtle)] text-[color:var(--ink)]">
                <Bell size={20} aria-hidden="true" />
              </span>
              <span className="min-w-0">
                <span className="block text-sm font-semibold text-[color:var(--ink)]">本机关注清单</span>
                <span className="block text-xs text-[color:var(--muted)] mt-0.5">
                  {localWatchCount > 0 ? `已暂存 ${localWatchCount} 项降价提醒` : "查看已关注的商品"}
                </span>
              </span>
            </span>
            <ArrowRight size={16} className="shrink-0 text-[color:var(--muted)]" aria-hidden="true" />
          </Link>

          <Link
            href={TOTP_TOOL_PATH}
            prefetch={false}
            className="surface-panel tactile flex items-center justify-between gap-3 p-4 hover:border-[color:var(--ink)] transition"
          >
            <span className="flex items-center gap-3 min-w-0">
              <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-[color:var(--subtle)] text-[color:var(--ink)]">
                <Key size={20} aria-hidden="true" />
              </span>
              <span className="min-w-0">
                <span className="block text-sm font-semibold text-[color:var(--ink)]">2FA 验证器</span>
                <span className="block text-xs text-[color:var(--muted)] mt-0.5">本地管理动态验证码</span>
              </span>
            </span>
            <ArrowRight size={16} className="shrink-0 text-[color:var(--muted)]" aria-hidden="true" />
          </Link>
        </section>

        <LoginModal
          isOpen={showLoginModal}
          onClose={() => setShowLoginModal(false)}
          onSuccess={() => loadData()}
        />
      </div>
    );
  }

  const { user, qq_bot_binding } = profile;

  return (
    <div className="max-w-4xl mx-auto space-y-8">
      {bindSuccess && (
        <div className="p-4 rounded-xl border border-[color:var(--success)]/30 bg-[color:var(--success-soft)] text-[color:var(--success)] text-sm flex items-center gap-3">
          <CheckCircle size={20} className="shrink-0" weight="fill" />
          <span>{bindSuccess}</span>
        </div>
      )}

      {migrationNotice && (
        <div
          role={migrationNotice.type === "warning" ? "alert" : "status"}
          className={`p-4 rounded-xl border text-sm flex flex-wrap items-center justify-between gap-3 ${
            migrationNotice.type === "warning"
              ? "border-[color:var(--warning)]/35 bg-[color:var(--warning-soft)] text-[color:var(--warning)]"
              : "border-[color:var(--success)]/30 bg-[color:var(--success-soft)] text-[color:var(--success)]"
          }`}
        >
          <span className="flex items-center gap-2.5 min-w-0">
            {migrationNotice.type === "warning" ? (
              <WarningCircle size={20} className="shrink-0" weight="fill" />
            ) : (
              <CheckCircle size={20} className="shrink-0" weight="fill" />
            )}
            <span>{migrationNotice.text}</span>
          </span>
          <Link
            href={WATCHLIST_PATH}
            prefetch={false}
            className="font-semibold underline underline-offset-4 shrink-0"
          >
            查看关注清单
          </Link>
        </div>
      )}

      {bindError && (
        <div className="p-4 rounded-xl border border-[color:var(--danger)]/30 bg-[color:var(--danger-soft)] text-[color:var(--danger)] text-sm flex items-center gap-3">
          <WarningCircle size={20} className="shrink-0" weight="fill" />
          <span>{bindError}</span>
        </div>
      )}

      {/* 1. Profile Card */}
      <section className="surface-panel p-6 sm:p-8 shadow-sm">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-6 pb-6 border-b hairline">
          <div className="flex items-center gap-4">
            <div className="w-16 h-16 rounded-full bg-[color:var(--ink)] text-[color:var(--panel)] flex items-center justify-center text-2xl font-bold uppercase shadow-sm">
              {/* Avatar URLs come from OAuth providers; only render http(s) so a
                  tampered value cannot become a javascript:/data: URI. */}
              {/^https?:\/\//i.test(user.avatar_url) ? (
                <img src={user.avatar_url} alt="" className="w-full h-full rounded-full object-cover" />
              ) : (
                user.nickname.slice(0, 1) || "U"
              )}
            </div>
            <div>
              <div className="flex items-center gap-2.5">
                <h2 className="text-xl font-bold text-[color:var(--ink)]">{user.nickname || "未命名用户"}</h2>
                {user.has_qq_bound && (
                  <span className="inline-flex items-center px-2 py-0.5 rounded text-[11px] font-semibold bg-sky-500/10 border border-sky-500/20 text-sky-800">
                    QQ 已互联
                  </span>
                )}
              </div>
              <p className="text-xs text-[color:var(--muted)] mt-1 font-mono">用户 ID: #{user.id}</p>
            </div>
          </div>

          <button
            type="button"
            onClick={handleLogout}
            className="button-secondary tactile inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-semibold text-[color:var(--muted)] hover:text-[color:var(--ink)] self-start sm:self-center"
          >
            <SignOut size={16} />
            <span>退出登录</span>
          </button>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-6 text-sm">
          <div className="flex items-center gap-3 text-[color:var(--ink)]">
            <Envelope size={18} className="text-[color:var(--muted)] shrink-0" />
            <span>邮箱：{user.email || "未绑定邮箱"}</span>
          </div>
          <div className="flex items-center gap-3 text-[color:var(--ink)]">
            <ChatCircleDots size={18} className="text-[color:var(--muted)] shrink-0" />
            <span>QQ 状态：{user.has_qq_bound ? "已绑定快捷登录" : "未绑定"}</span>
          </div>
          <div className="flex items-center justify-between gap-3 text-[color:var(--ink)]">
            <div className="flex items-center gap-3">
              <LockKey size={18} className="text-[color:var(--muted)] shrink-0" />
              <span>登录密码：{user.has_password ? "已设置" : "未设置"}</span>
            </div>
            {user.email ? (
              <button
                type="button"
                onClick={() => {
                  setShowPasswordForm((prev) => !prev);
                  setPwMsg(null);
                }}
                className="button-secondary tactile px-3 py-1.5 rounded-lg text-xs font-semibold whitespace-nowrap shrink-0"
              >
                {user.has_password ? "修改密码" : "设置密码"}
              </button>
            ) : null}
          </div>
        </div>

        {pwMsg && !showPasswordForm && (
          <div
            className={`mt-4 p-3 rounded-lg text-xs flex items-center gap-2 ${
              pwMsg.type === "success"
                ? "bg-emerald-500/10 border border-emerald-500/20 text-emerald-800"
                : "bg-rose-500/10 border border-rose-500/20 text-rose-800"
            }`}
          >
            {pwMsg.type === "success" ? (
              <CheckCircle size={16} weight="fill" className="shrink-0" />
            ) : (
              <WarningCircle size={16} weight="fill" className="shrink-0" />
            )}
            <span>{pwMsg.text}</span>
          </div>
        )}

        {showPasswordForm && user.email ? (
          <form onSubmit={handleSavePassword} className="mt-6 pt-6 border-t hairline space-y-4">
            <div>
              <h3 className="text-sm font-bold text-[color:var(--ink)] mb-1">
                {user.has_password ? "修改登录密码" : "设置登录密码"}
              </h3>
              <p className="text-xs text-[color:var(--muted)] leading-relaxed">
                {user.has_password
                  ? "修改成功后，其他设备上的登录会话将自动退出，当前设备保持登录。"
                  : "设置后可在登录弹窗使用「邮箱 + 密码」快捷登录。密码需 8-64 位，且同时包含字母和数字。"}
              </p>
            </div>

            {user.has_password && (
              <div>
                <label className="block text-xs font-semibold text-[color:var(--ink)] mb-1.5">当前密码</label>
                <input
                  type="password"
                  autoComplete="current-password"
                  placeholder="请输入当前密码"
                  value={pwCurrent}
                  disabled={pwSaving}
                  onChange={(e) => setPwCurrent(e.target.value)}
                  className="field text-xs sm:text-sm py-2 px-3.5 rounded-xl w-full"
                />
              </div>
            )}
            <div>
              <label className="block text-xs font-semibold text-[color:var(--ink)] mb-1.5">新密码</label>
              <input
                type="password"
                autoComplete="new-password"
                placeholder="8-64 位，需包含字母和数字"
                maxLength={64}
                value={pwNew}
                disabled={pwSaving}
                onChange={(e) => setPwNew(e.target.value)}
                className="field text-xs sm:text-sm py-2 px-3.5 rounded-xl w-full"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-[color:var(--ink)] mb-1.5">确认新密码</label>
              <input
                type="password"
                autoComplete="new-password"
                placeholder="再次输入新密码"
                maxLength={64}
                value={pwConfirm}
                disabled={pwSaving}
                onChange={(e) => setPwConfirm(e.target.value)}
                className="field text-xs sm:text-sm py-2 px-3.5 rounded-xl w-full"
              />
            </div>

            {pwMsg && (
              <div
                className={`p-3 rounded-lg text-xs flex items-center gap-2 ${
                  pwMsg.type === "success"
                    ? "bg-emerald-500/10 border border-emerald-500/20 text-emerald-800"
                    : "bg-rose-500/10 border border-rose-500/20 text-rose-800"
                }`}
              >
                {pwMsg.type === "success" ? (
                  <CheckCircle size={16} weight="fill" className="shrink-0" />
                ) : (
                  <WarningCircle size={16} weight="fill" className="shrink-0" />
                )}
                <span>{pwMsg.text}</span>
              </div>
            )}

            <div className="flex items-center gap-3">
              <button
                type="submit"
                disabled={
                  pwSaving ||
                  !pwNew ||
                  !pwConfirm ||
                  (user.has_password && !pwCurrent)
                }
                className="button-primary tactile px-5 py-2 rounded-xl text-xs sm:text-sm font-semibold disabled:opacity-50 disabled:cursor-not-allowed inline-flex items-center justify-center gap-1.5"
              >
                <LockKey size={14} weight="fill" />
                <span>{pwSaving ? "正在保存..." : user.has_password ? "确认修改" : "保存密码"}</span>
              </button>
              <button
                type="button"
                onClick={resetPasswordForm}
                className="px-4 py-2 rounded-xl text-xs font-semibold text-[color:var(--muted)] hover:text-[color:var(--ink)] transition"
              >
                取消
              </button>
            </div>
          </form>
        ) : null}
      </section>

      {/* 1b. Saved 2FA Authenticator Vault */}
      <section id="account-2fa" className="surface-panel p-6 sm:p-8 shadow-sm space-y-5">
        <div className="flex items-start gap-3">
          <div className="grid h-10 w-10 shrink-0 place-items-center rounded-lg bg-[color:var(--subtle)] text-[color:var(--ink)]">
            <Key size={18} weight="fill" />
          </div>
          <div>
            <h3 className="text-lg font-bold text-[color:var(--ink)]">我的 2FA 验证码</h3>
            <p className="text-xs sm:text-sm text-[color:var(--muted)] mt-1 leading-6">
              已保存的 2FA 密钥加密同步至个人账号，随时查看实时动态验证码或一键复制。
            </p>
          </div>
        </div>
        <TotpVault mode="compact" knownUserId={user.id} />
      </section>

      {/* 1c. Merchant & Relay Self-Service (My Shops & My Relays) */}
      {(() => {
        const renderedEpoch = authEpochRef.current;
        const failedList = [shopsError, relaysError].filter(Boolean);
        const combinedError = failedList.length > 0 ? `${failedList.join("、")}暂时加载失败，请点击重试` : null;
        return (
          <AccountSelfServiceSections
            key={user.id}
            shops={myShops}
            relays={myRelays}
            loading={selfServiceLoading}
            error={combinedError}
            onRetry={loadSelfService}
            onShopUpdated={(updated) => {
              if (authEpochRef.current !== renderedEpoch) return;
              const interruptedLoad = shopsInFlightRef.current;
              shopsReqGenRef.current += 1;
              shopsInFlightRef.current = false;
              setMyShops((prev) => prev.map((item) => (item.intake_id === updated.intake_id ? updated : item)));
              if (interruptedLoad) {
                void reloadShops();
              }
            }}
            onRelayUpdated={(updated) => {
              if (authEpochRef.current !== renderedEpoch) return;
              const interruptedLoad = relaysInFlightRef.current;
              relaysReqGenRef.current += 1;
              relaysInFlightRef.current = false;
              setMyRelays((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
              if (interruptedLoad) {
                void reloadRelays();
              }
            }}
          />
        );
      })()}

      {/* 2. Coupon Wallet Section */}
      <section className="surface-panel p-6 sm:p-8 shadow-sm space-y-6">
        <div className="flex items-start gap-3">
          <div className="grid h-10 w-10 shrink-0 place-items-center rounded-lg bg-[color:var(--subtle)] text-[color:var(--ink)]">
            <Gift size={18} weight="fill" />
          </div>
          <div>
            <h3 className="text-lg font-bold text-[color:var(--ink)]">我的优惠券</h3>
            <p className="text-xs sm:text-sm text-[color:var(--muted)] mt-1 leading-6">
              已领取的优惠券会按适用店铺独立保存；活动口令和彩蛋领取的优惠券也会自动进入这里。使用前请以对应店铺的结算规则为准。
            </p>
          </div>
        </div>

        {/* Redeem Input Box */}
        <div className="p-4 rounded-xl border border-[color:var(--line)] bg-[color:var(--paper)]">
          <form onSubmit={handleRedeem} className="flex flex-col sm:flex-row items-center gap-3">
            <div className="relative flex-1 w-full">
              <input
                type="text"
                placeholder="输入活动口令或优惠券码（例如 RADAR888）"
                value={redeemCode}
                onChange={(e) => setRedeemCode(e.target.value)}
                className="field text-xs sm:text-sm py-2 px-3.5 rounded-xl w-full"
              />
            </div>
            <button
              type="submit"
              disabled={redeemLoading || !redeemCode.trim()}
              className="button-primary tactile px-5 py-2 rounded-xl text-xs sm:text-sm font-semibold whitespace-nowrap w-full sm:w-auto disabled:opacity-50 inline-flex items-center justify-center gap-1.5"
            >
              <Sparkle size={14} weight="fill" />
              <span>{redeemLoading ? "兑换中..." : "立即兑换"}</span>
            </button>
          </form>
          <p className="mt-2.5 text-[11px] leading-5 text-[color:var(--muted)]">
            优惠券由对应店铺提供，不影响 PriceMemo 的报价排序；具体抵扣、退款和使用限制以店铺结算页为准。
          </p>

          {redeemMsg && (
            <div
              className={`mt-3 p-3 rounded-lg text-xs flex items-center gap-2 ${
                redeemMsg.type === "success"
                  ? "bg-emerald-500/10 border border-emerald-500/20 text-emerald-800"
                  : "bg-rose-500/10 border border-rose-500/20 text-rose-800"
              }`}
            >
              {redeemMsg.type === "success" ? (
                <CheckCircle size={16} weight="fill" className="shrink-0" />
              ) : (
                <WarningCircle size={16} weight="fill" className="shrink-0" />
              )}
              <span>{redeemMsg.text}</span>
            </div>
          )}
        </div>

        {/* Coupons List */}
        <div className="space-y-3">
          <div className="flex items-center justify-between gap-3 text-xs font-semibold tracking-wider text-[color:var(--muted)] uppercase">
            <span>已领取的优惠券 ({coupons.length})</span>
            <span className="text-[11px] text-[color:var(--muted)] normal-case tracking-normal font-medium">使用规则以对应店铺为准</span>
          </div>

          {coupons.length === 0 ? (
            <div className="p-8 rounded-xl border border-dashed border-[color:var(--line)] text-center text-[color:var(--muted)] space-y-2">
              <Ticket size={32} className="mx-auto text-[color:var(--muted)] opacity-60" />
              <p className="text-xs font-medium">暂时还没有优惠券</p>
              <p className="text-[11px] max-w-sm mx-auto opacity-75">
                浏览商品时可能遇到优惠券彩蛋，也可以在上方输入活动口令进行兑换。
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
              {coupons.map((coupon) => {
                const isAccountReward = coupon.reward_type === "account";
                const isExpired =
                  Boolean(coupon.expires_at) &&
                  new Date(coupon.expires_at as string).getTime() < Date.now();
                const isUsable = !coupon.is_used && !isExpired;
                const hasShopUrl = Boolean(coupon.shop_url?.trim());
                const trimmedShopName = coupon.shop_name?.trim() || "";
                const shopLabel = trimmedShopName || (isAccountReward ? "站内福利" : "未指定店铺");
                let headerScopeTitle = shopLabel;
                if (isAccountReward) {
                  headerScopeTitle = trimmedShopName ? `成品号 · ${trimmedShopName}` : "成品账号 / 站内福利";
                }
                let footerScopeText = `仅限 ${shopLabel} 使用`;
                if (isAccountReward) {
                  footerScopeText = trimmedShopName ? `来源：${trimmedShopName}` : "站内彩蛋 / 福利兑换";
                }
                let statusLabel = "可使用";
                let statusClass = "bg-emerald-500/15 border-emerald-500/30 text-emerald-800";
                if (coupon.is_used) {
                  statusLabel = "已核销";
                  statusClass = "bg-zinc-500/15 border-zinc-500/30 text-zinc-600";
                } else if (isExpired) {
                  statusLabel = "已过期";
                  statusClass = "bg-rose-500/15 border-rose-500/30 text-rose-700";
                }
                let copyLabel = "复制";
                if (copiedCode === coupon.code) {
                  copyLabel = "已复制";
                } else if (copyFailedCode === coupon.code) {
                  copyLabel = "复制失败";
                }
                let actionControl: React.ReactNode = null;
                if (isUsable && hasShopUrl) {
                  actionControl = (
                    <a
                      href={coupon.shop_url}
                      target="_blank"
                      rel="noreferrer"
                      onClick={(event) => {
                        handleShopOutboundClick(event, {
                          url: coupon.shop_url,
                          shopName: coupon.shop_name,
                          itemName: coupon.name,
                        });
                      }}
                      onAuxClick={(event) => {
                        handleShopOutboundAuxClick(event, {
                          url: coupon.shop_url,
                          shopName: coupon.shop_name,
                          itemName: coupon.name,
                        });
                      }}
                      className="button-primary tactile px-3 py-1 rounded-lg text-xs font-semibold inline-flex items-center justify-center gap-1 shrink-0"
                    >
                      <span>{isAccountReward ? "前往使用" : "去店铺使用"}</span>
                      <ArrowSquareOut size={12} />
                    </a>
                  );
                } else if (isUsable && !isAccountReward) {
                  actionControl = (
                    <span
                      className="px-3 py-1 rounded-lg text-xs font-semibold inline-flex items-center justify-center gap-1 shrink-0 border border-[color:var(--line)] text-[color:var(--muted)] cursor-not-allowed"
                      title="该优惠券暂未配置店铺跳转链接"
                    >
                      <span>店铺链接未配置</span>
                    </span>
                  );
                } else if (!isUsable) {
                  actionControl = (
                    <span
                      className="px-3 py-1 rounded-lg text-xs font-semibold inline-flex items-center justify-center gap-1 shrink-0 border border-[color:var(--line)] text-[color:var(--muted)] cursor-not-allowed"
                      title={coupon.is_used ? "该券已核销，无法再次使用" : "该券已过期"}
                    >
                      <span>{coupon.is_used ? "已核销" : "已过期"}</span>
                    </span>
                  );
                }
                return (
                <div
                  key={coupon.id}
                  className={`relative overflow-hidden rounded-xl border p-4 flex flex-col justify-between gap-3 shadow-xs ${
                    isUsable
                      ? "border-[color:var(--line-strong)] bg-[color:var(--panel)]"
                      : "border-[color:var(--line)] bg-[color:var(--subtle)]/30 opacity-70"
                  }`}
                >
                  <div className="flex items-center justify-between gap-3">
                    <div className="min-w-0">
                      <p className="text-[10px] font-semibold tracking-[.06em] text-[color:var(--muted)] uppercase">
                        {isAccountReward ? "福利类型" : "适用店铺"}
                      </p>
                      <p className="mt-0.5 truncate text-xs font-bold text-[color:var(--ink)]" title={shopLabel}>
                        {headerScopeTitle}
                      </p>
                    </div>
                    <span className={`px-2 py-0.5 rounded text-[10px] font-semibold border shrink-0 ${statusClass}`}>
                      {statusLabel}
                    </span>
                  </div>

                  <div>
                    {isAccountReward ? (
                      <>
                        <span className="inline-flex items-center rounded-full bg-indigo-500/15 border border-indigo-500/25 px-2 py-0.5 text-[10px] font-bold text-indigo-800">
                          成品账号 / 免费福利
                        </span>
                        <h4 className="text-sm font-bold text-[color:var(--ink)] mt-1.5 break-words">
                          {coupon.name}
                        </h4>
                      </>
                    ) : (
                      <>
                        <div className="flex items-baseline gap-1 text-[color:var(--ink)]">
                          <span className="text-xs font-bold">¥</span>
                          <span className="text-2xl font-black tracking-tight">{coupon.discount_amount}</span>
                          <span className="ml-1.5 text-xs text-[color:var(--muted)]">
                            满 {coupon.min_spend} 元可用
                          </span>
                        </div>
                        <h4 className="text-xs sm:text-sm font-bold text-[color:var(--ink)] mt-1.5 break-words">
                          {coupon.name}
                        </h4>
                      </>
                    )}
                    {coupon.usage_note ? (
                      <p className="mt-2 rounded-lg border border-[color:var(--line)] bg-[color:var(--subtle)]/60 px-2.5 py-1.5 text-[11px] leading-relaxed text-[color:var(--ink)] whitespace-pre-wrap break-words">
                        {coupon.usage_note}
                      </p>
                    ) : null}
                  </div>

                  <div className="pt-2.5 border-t hairline space-y-2 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[11px] text-[color:var(--muted)]">
                        {isAccountReward ? "账号 / 福利内容：" : "券码："}
                      </span>
                      <div className="flex items-center gap-1.5 shrink-0">
                        <button
                          type="button"
                          onClick={() => handleCopy(coupon.code)}
                          className="button-secondary tactile p-1.5 rounded-lg text-xs inline-flex items-center gap-1 shrink-0"
                          title={isAccountReward ? "复制内容" : "复制券码"}
                        >
                          {copiedCode === coupon.code ? (
                            <Check size={14} className="text-emerald-700" weight="bold" />
                          ) : (
                            <Copy size={14} />
                          )}
                          <span className="text-[11px]">{copyLabel}</span>
                        </button>

                        {actionControl}
                      </div>
                    </div>

                    <code className="block w-full max-h-40 overflow-y-auto px-2.5 py-1.5 rounded-lg bg-[color:var(--subtle)]/50 border border-[color:var(--line)] font-mono font-bold text-[color:var(--ink)] text-xs leading-relaxed break-all select-all">
                      {coupon.code}
                    </code>
                  </div>

                  <div className="text-[10px] text-[color:var(--muted)] flex flex-wrap items-center justify-between gap-2">
                    <span>{footerScopeText}</span>
                    <span>有效期至：{new Date(coupon.expires_at).toLocaleDateString()}</span>
                  </div>
                </div>
                );
              })}
            </div>
          )}
        </div>
      </section>

      {/* 3. QQ Bot Notification Card (Hidden when bot_enabled is false) */}
      {(profile.bot_enabled ?? true) && (
        <section className="surface-panel p-6 sm:p-8 shadow-sm space-y-6">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div>
              <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full border border-sky-500/20 bg-sky-500/10 text-sky-800 text-xs font-semibold mb-2">
                <ChatCircleDots size={14} />
                <span>QQ 机器人实时推送</span>
              </div>
              <h3 className="text-lg font-bold text-[color:var(--ink)]">价格波动自动通知</h3>
              <p className="text-xs sm:text-sm text-[color:var(--muted)] mt-1">
                每次网站执行价格同步时，若发现监控的商品有降价或涨价变动，机器人将自动向您发送私聊通知。
              </p>
            </div>

            {qq_bot_binding && (
              <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full border border-emerald-600/20 bg-emerald-500/10 text-emerald-800 text-xs font-semibold self-start sm:self-center">
                <span className="w-2 h-2 rounded-full bg-emerald-600 animate-pulse" />
                <span>已连接推送</span>
              </span>
            )}
          </div>

          {qq_bot_binding ? (
            /* Bound View */
            <div className="space-y-6 pt-2">
              <div className="p-4 rounded-xl border border-[color:var(--line)] bg-[color:var(--paper)] flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                <div>
                  <p className="text-xs text-[color:var(--muted)] font-medium">绑定的 QQ 接收标识</p>
                  <p className="text-sm font-mono font-bold text-[color:var(--ink)] mt-0.5">{qq_bot_binding.target_id}</p>
                </div>
                <button
                  type="button"
                  onClick={handleUnbind}
                  className="text-xs text-[color:var(--danger)] hover:underline font-semibold transition self-start sm:self-center"
                >
                  解绑当前 QQ
                </button>
              </div>

              <div className="space-y-3">
                <h4 className="text-xs font-semibold tracking-wider text-[color:var(--muted)] uppercase">通知偏好配置</h4>

                {/* Toggle Drop */}
                <label className="flex items-center justify-between p-3.5 rounded-xl border border-[color:var(--line)] bg-[color:var(--panel)] hover:bg-[color:var(--paper)] cursor-pointer transition">
                  <div className="space-y-0.5">
                    <span className="text-sm font-semibold text-[color:var(--ink)] flex items-center gap-2">
                      📉 降价通知
                    </span>
                    <p className="text-xs text-[color:var(--muted)]">当监控商品价格下调时，私聊推送降幅、优惠信息与直达链接</p>
                  </div>
                  <input
                    type="checkbox"
                    checked={qq_bot_binding.notify_price_drop}
                    disabled={prefSaving}
                    onChange={() => handleTogglePref("notify_price_drop", qq_bot_binding.notify_price_drop)}
                    className="w-4 h-4 rounded border-[color:var(--line-strong)] accent-[color:var(--ink)]"
                  />
                </label>

                {/* Toggle Hike */}
                <label className="flex items-center justify-between p-3.5 rounded-xl border border-[color:var(--line)] bg-[color:var(--panel)] hover:bg-[color:var(--paper)] cursor-pointer transition">
                  <div className="space-y-0.5">
                    <span className="text-sm font-semibold text-[color:var(--ink)] flex items-center gap-2">
                      📈 涨价通知
                    </span>
                    <p className="text-xs text-[color:var(--muted)]">当监控商品价格上调时，私聊推送涨幅提醒</p>
                  </div>
                  <input
                    type="checkbox"
                    checked={qq_bot_binding.notify_price_hike}
                    disabled={prefSaving}
                    onChange={() => handleTogglePref("notify_price_hike", qq_bot_binding.notify_price_hike)}
                    className="w-4 h-4 rounded border-[color:var(--line-strong)] accent-[color:var(--ink)]"
                  />
                </label>

                {/* Toggle Global Active */}
                <label className="flex items-center justify-between p-3.5 rounded-xl border border-[color:var(--line)] bg-[color:var(--panel)] hover:bg-[color:var(--paper)] cursor-pointer transition">
                  <div className="space-y-0.5">
                    <span className="text-sm font-semibold text-[color:var(--ink)] flex items-center gap-2">
                      🔔 推送总开关
                    </span>
                    <p className="text-xs text-[color:var(--muted)]">一键暂停或恢复 QQ 机器人的全部私聊变动推送</p>
                  </div>
                  <input
                    type="checkbox"
                    checked={qq_bot_binding.is_active}
                    disabled={prefSaving}
                    onChange={() => handleTogglePref("is_active", qq_bot_binding.is_active)}
                    className="w-4 h-4 rounded border-[color:var(--line-strong)] accent-[color:var(--ink)]"
                  />
                </label>
              </div>
            </div>
          ) : (
            /* Unbound View */
            <div className="space-y-6 pt-2">
              {/* 1. Quick One-Click Bind if user already authenticated via QQ */}
              {user.has_qq_bound && (
                <div className="p-4 rounded-xl border border-sky-500/30 bg-sky-500/10 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                  <div className="space-y-1">
                    <div className="flex items-center gap-2">
                      <span className="inline-flex items-center gap-1 text-[11px] font-semibold px-2 py-0.5 rounded bg-sky-500/20 text-sky-900">
                        <Lightning size={12} weight="fill" />
                        快捷绑定
                      </span>
                      <h4 className="text-sm font-bold text-[color:var(--ink)]">一键绑定当前登录的 QQ 账号</h4>
                    </div>
                    <p className="text-xs text-[color:var(--muted)]">
                      系统检测到您已使用 QQ 登录，无需额外扫码，点击即可直接开通降价与涨价机器人提醒。
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={handleBindCurrentQQ}
                    disabled={bindStarting}
                    className="button-primary tactile inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-xl text-xs font-semibold shrink-0 disabled:opacity-50"
                  >
                    <Lightning size={15} weight="fill" />
                    <span>{bindStarting ? "开通中..." : "一键绑定当前 QQ"}</span>
                  </button>
                </div>
              )}

              {!bindSession ? (
                <div className="p-8 rounded-2xl border border-[color:var(--line)] bg-[color:var(--paper)] text-center space-y-4">
                  <div className="w-12 h-12 rounded-xl border border-sky-500/20 bg-sky-500/10 text-sky-800 flex items-center justify-center mx-auto">
                    <QrCode size={24} />
                  </div>
                  <div>
                    <h4 className="text-base font-bold text-[color:var(--ink)]">手机 QQ 扫码绑定机器人</h4>
                    <p className="text-xs text-[color:var(--muted)] mt-1 max-w-md mx-auto leading-relaxed">
                      使用手机 QQ 扫一扫下方二维码即可一键绑定授权。无需繁琐指令，扫码即刻享受私聊降价通知。
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={handleStartBind}
                    disabled={bindStarting}
                    className="button-primary tactile inline-flex items-center gap-2 px-5 py-2.5 rounded-xl text-sm font-semibold"
                  >
                    <QrCode size={18} />
                    <span>{bindStarting ? "正在生成二维码..." : "获取手机 QQ 绑定二维码"}</span>
                  </button>
                </div>
              ) : (
                /* Active Binding Session Display with QR Code */
                <div className="p-6 sm:p-8 rounded-2xl border border-[color:var(--line-strong)] bg-[color:var(--paper)] space-y-5 animate-in fade-in duration-200">
                  <div className="text-center space-y-1.5">
                    <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full border border-sky-500/20 bg-sky-500/10 text-sky-800 text-xs font-semibold">
                      <QrCode size={14} />
                      <span>手机 QQ 扫码授权</span>
                    </div>
                    <h4 className="text-base sm:text-lg font-bold text-[color:var(--ink)]">请使用手机 QQ 扫描下方二维码</h4>
                    <p className="text-xs text-[color:var(--muted)] max-w-sm mx-auto">
                      手机 QQ 扫码确认后，系统将自动建立绑定并开启实时私聊推送。
                    </p>
                  </div>

                  {/* Clean QR Code Frame */}
                  <div className="flex flex-col items-center justify-center p-5 rounded-2xl border border-[color:var(--line-strong)] bg-[color:var(--panel)] max-w-xs mx-auto shadow-sm">
                    <div className="account-qr p-3 rounded-xl border border-[color:var(--line)]">
                      {qrDataUrl ? (
                        <img src={qrDataUrl} alt="QQ 扫码绑定二维码" className="w-48 h-48 object-contain" />
                      ) : qrError ? (
                        <div className="w-48 h-48 flex flex-col items-center justify-center text-[color:var(--muted)] text-xs gap-2 px-3 text-center">
                          <span>二维码生成失败</span>
                          <span className="text-[10px]">请点击下方按钮重新生成，或使用绑定码手动绑定</span>
                        </div>
                      ) : bindSession.qrcode_url ? (
                        <div className="w-48 h-48 flex flex-col items-center justify-center text-[color:var(--muted)] text-xs gap-2">
                          <div className="w-6 h-6 border-2 border-[color:var(--ink)] border-t-transparent rounded-full animate-spin" />
                          <span>正在渲染二维码...</span>
                        </div>
                      ) : (
                        <div className="w-48 h-48 flex flex-col items-center justify-center text-[color:var(--muted)] text-xs gap-2 px-3 text-center">
                          <span>当前未提供扫码入口</span>
                          <span className="text-[10px]">请使用下方绑定码在机器人私聊中完成绑定</span>
                        </div>
                      )}
                    </div>

                    <div className="mt-4 flex items-center gap-2 text-xs font-medium text-[color:var(--muted)]">
                      <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse" />
                      <span>等待手机扫码中，授权后自动绑定...</span>
                    </div>

                    {bindSession.qrcode_url && (
                      <div className="mt-4 pt-3 border-t hairline w-full">
                        <a
                          href={bindSession.qrcode_url}
                          target="_blank"
                          rel="noreferrer"
                          className="button-secondary tactile w-full text-center py-2 px-3 rounded-lg text-xs font-semibold block"
                        >
                          在当前设备直接打开 QQ 授权 →
                        </a>
                      </div>
                    )}
                  </div>

                  {/* Secondary alternative methods */}
                  <details className="text-xs text-[color:var(--muted)] max-w-md mx-auto pt-2">
                    <summary className="cursor-pointer hover:text-[color:var(--ink)] select-none text-center transition py-1">
                      遇到问题？可点击展开备选绑定方式 ▼
                    </summary>
                    <div className="mt-3 p-4 rounded-xl border border-[color:var(--line)] bg-[color:var(--panel)] space-y-4 text-left">
                      <div>
                        <p className="font-bold text-[color:var(--ink)]">备选方式一：向机器人发送私聊指令</p>
                        <p className="text-[color:var(--muted)] mt-1">
                          在 QQ 中找到 PriceMemo 机器人，直接发送：
                          <code className="inline-block mt-1 px-2 py-0.5 rounded border border-[color:var(--line)] bg-[color:var(--paper)] font-mono text-emerald-700 font-bold">
                            /bind {bindSession.bind_code}
                          </code>
                        </p>
                      </div>
                    </div>
                  </details>

                  <div className="text-center pt-2">
                    <button
                      type="button"
                      onClick={() => setBindSession(null)}
                      className="text-xs text-[color:var(--muted)] hover:text-[color:var(--ink)] hover:underline transition"
                    >
                      取消本次绑定
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}
        </section>
      )}

      {/* 3. Watchlist quick link */}
      <section className="surface-panel p-6 sm:p-8 flex flex-col sm:flex-row items-center justify-between gap-4 shadow-sm">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl border border-emerald-600/20 bg-emerald-500/10 text-emerald-800 flex items-center justify-center shrink-0">
            <Bell size={20} />
          </div>
          <div>
            <h4 className="text-sm font-bold text-[color:var(--ink)]">管理您的关注清单</h4>
            <p className="text-xs text-[color:var(--muted)] mt-0.5">查看当前在浏览器中关注的重点比价商品</p>
          </div>
        </div>
        <Link
          href="/watchlist"
          className="button-secondary tactile px-4 py-2 rounded-xl text-xs font-semibold shrink-0"
        >
          前往关注清单 →
        </Link>
      </section>
    </div>
  );
}
