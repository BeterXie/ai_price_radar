"use client";
import { BRAND } from "@/lib/brands";

import React, { useState, useEffect, useRef, useCallback } from "react";
import { createPortal } from "react-dom";
import { X } from "@phosphor-icons/react";
import { SlidingThumb } from "@/components/motion/sliding-segments";
import { dismissGlassDialog, LiquidGlassLayers } from "@/components/motion/liquid-glass";
import type { AuthSessionState } from "@/lib/types";
import {
  loginWithPassword,
  requestEmailLoginCode,
  setAccountPassword,
  verifyEmailLoginCode,
} from "@/lib/auth-client";
import { validatePasswordConfirmation } from "@/lib/password-policy";

interface LoginModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSuccess: (session: AuthSessionState) => void;
}

type LoginMode = "code" | "password";

const FOCUSABLE_SELECTOR =
  'a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';

export function LoginModal({ isOpen, onClose, onSuccess }: LoginModalProps) {
  const [mounted, setMounted] = useState(false);
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [mode, setMode] = useState<LoginMode>("code");
  const [password, setPassword] = useState("");
  const [step, setStep] = useState<"email" | "code" | "set-password">("email");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [countdown, setCountdown] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);

  const dialogRef = useRef<HTMLDivElement | null>(null);
  const emailInputRef = useRef<HTMLInputElement | null>(null);
  const codeInputRef = useRef<HTMLInputElement | null>(null);
  const passwordInputRef = useRef<HTMLInputElement | null>(null);
  const newPasswordInputRef = useRef<HTMLInputElement | null>(null);
  // The email the pending code was requested for. Verification must use it,
  // not whatever is currently typed into the (still editable) input.
  const requestedEmailRef = useRef<string>("");
  const requestGenerationRef = useRef(0);
  // Verified session held while the first-login "set password" step is shown;
  // onSuccess fires only after the user saves a password or explicitly skips.
  const pendingSessionRef = useRef<AuthSessionState | null>(null);

  const closeModal = useCallback(() => {
    requestGenerationRef.current += 1;
    requestedEmailRef.current = "";
    pendingSessionRef.current = null;
    setLoading(false);
    onClose();
  }, [onClose]);

  const dismiss = useCallback(() => {
    if (loading) closeModal();
    else dismissGlassDialog(dialogRef.current, closeModal);
  }, [closeModal, loading]);

  useEffect(() => {
    setMounted(true);
  }, []);

  useEffect(() => {
    if (countdown <= 0) return;
    const timer = setInterval(() => {
      setCountdown((prev) => prev - 1);
    }, 1000);
    return () => clearInterval(timer);
  }, [countdown]);

  useEffect(() => {
    if (isOpen) return;
    requestGenerationRef.current += 1;
    requestedEmailRef.current = "";
    pendingSessionRef.current = null;
    setLoading(false);
    setStep("email");
    setMode("code");
    setCode("");
    setPassword("");
    setNewPassword("");
    setConfirmPassword("");
    setError(null);
    setInfo(null);
  }, [isOpen]);

  // Focus management: move focus into the dialog on open, keep Tab inside it,
  // close on Escape, and restore focus to the trigger on close.
  useEffect(() => {
    if (!isOpen || !mounted) return;
    const previouslyFocused = document.activeElement as HTMLElement | null;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = overflow;
      previouslyFocused?.focus?.({ preventScroll: true });
    };
  }, [isOpen, mounted]);

  useEffect(() => {
    if (!isOpen || !mounted) return;
    if (dialogRef.current?.contains(document.activeElement) && document.activeElement?.matches('[role="tab"]')) return;
    const focusTarget =
      step === "code"
        ? codeInputRef.current
        : step === "set-password"
          ? newPasswordInputRef.current
          : emailInputRef.current;
    (focusTarget || dialogRef.current)?.focus?.();
  }, [isOpen, mounted, step]);

  useEffect(() => {
    if (!isOpen || !mounted) return;

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        dismiss();
        return;
      }
      if (event.key !== "Tab") return;
      const container = dialogRef.current;
      if (!container) return;
      const focusable = Array.from(
        container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)
      ).filter(el => !el.matches(":disabled") && (el.offsetParent !== null || el === document.activeElement));
      if (focusable.length === 0) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (!container.contains(document.activeElement)) {
        event.preventDefault();
        (event.shiftKey ? last : first).focus();
      } else if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };

    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [dismiss, isOpen, mounted]);

  const handleBackToEmail = useCallback(() => {
    // Reset before showing the email step so a late response from the previous
    // request cannot drive the new flow.
    requestGenerationRef.current += 1;
    requestedEmailRef.current = "";
    setLoading(false);
    setStep("email");
    setCode("");
    setError(null);
    setInfo(null);
  }, []);

  const switchMode = useCallback((next: LoginMode) => {
    if (loading || next === mode) return;
    requestGenerationRef.current += 1;
    requestedEmailRef.current = "";
    setCode("");
    setMode(next);
    setStep("email");
    setError(null);
    setInfo(null);
  }, [loading, mode]);

  if (!isOpen || !mounted) return null;

  const handleSendCode = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    const cleanEmail = email.trim();
    if (!cleanEmail || !cleanEmail.includes("@")) {
      setError("请输入有效的邮箱地址");
      return;
    }
    setError(null);
    setInfo(null);
    setLoading(true);
    const requestEmail = cleanEmail;
    const generation = ++requestGenerationRef.current;
    try {
      const res = await requestEmailLoginCode(requestEmail);
      if (generation !== requestGenerationRef.current) return;
      if (res.success) {
        // Freeze the email this code belongs to and verify against it later.
        requestedEmailRef.current = requestEmail;
        setStep("code");
        setCountdown(res.retry_after || 60);
        setInfo(res.message || "验证码已发送至您的邮箱");
      } else {
        setError(res.message);
        if (res.retry_after > 0) setCountdown(res.retry_after);
      }
    } catch (err: unknown) {
      if (generation !== requestGenerationRef.current) return;
      setError(err instanceof Error ? err.message : "发送失败，请稍后重试");
    } finally {
      if (generation === requestGenerationRef.current) setLoading(false);
    }
  };

  const handleVerify = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!/^\d{6}$/.test(code.trim())) {
      setError("请输入收到的 6 位验证码");
      return;
    }
    setError(null);
    setLoading(true);
    const verifyEmail = requestedEmailRef.current || email.trim();
    const generation = ++requestGenerationRef.current;
    try {
      const session = await verifyEmailLoginCode(verifyEmail, code.trim());
      if (generation !== requestGenerationRef.current) return;
      if (session.authenticated) {
        // First login (account just created or never had a password): offer
        // the one-time set-password step before handing the session back.
        if (session.user && session.user.has_password === false) {
          pendingSessionRef.current = session;
          setNewPassword("");
          setConfirmPassword("");
          setError(null);
          setInfo(null);
          setStep("set-password");
          setLoading(false);
          return;
        }
        onSuccess(session);
        closeModal();
      } else {
        setError("登录验证失败，请重试");
      }
    } catch (err: unknown) {
      if (generation !== requestGenerationRef.current) return;
      setError(err instanceof Error ? err.message : "验证码错误或已失效");
    } finally {
      if (generation === requestGenerationRef.current) setLoading(false);
    }
  };

  const handlePasswordLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanEmail = email.trim();
    if (!cleanEmail || !cleanEmail.includes("@")) {
      setError("请输入有效的邮箱地址");
      return;
    }
    if (!password) {
      setError("请输入登录密码");
      return;
    }
    setError(null);
    setInfo(null);
    setLoading(true);
    const generation = ++requestGenerationRef.current;
    try {
      const session = await loginWithPassword(cleanEmail, password);
      if (generation !== requestGenerationRef.current) return;
      if (session.authenticated) {
        onSuccess(session);
        closeModal();
      } else {
        setError("邮箱或密码错误");
      }
    } catch (err: unknown) {
      if (generation !== requestGenerationRef.current) return;
      setError(err instanceof Error ? err.message : "登录失败，请稍后重试");
    } finally {
      if (generation === requestGenerationRef.current) setLoading(false);
    }
  };

  const handleSetPassword = async (e: React.FormEvent) => {
    e.preventDefault();
    const policyError = validatePasswordConfirmation(newPassword, confirmPassword);
    if (policyError) {
      setError(policyError);
      return;
    }
    setError(null);
    setLoading(true);
    try {
      const result = await setAccountPassword({ password: newPassword });
      if (result.success) {
        const pending = pendingSessionRef.current;
        const session: AuthSessionState = pending
          ? {
              ...pending,
              user: pending.user ? { ...pending.user, has_password: true } : pending.user,
            }
          : { authenticated: true, user: null };
        onSuccess(session);
        closeModal();
      } else {
        setError(result.message || "密码设置失败，请稍后重试");
        setLoading(false);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "密码设置失败，请稍后重试");
      setLoading(false);
    }
  };

  const handleSkipSetPassword = () => {
    const pending = pendingSessionRef.current;
    if (pending) onSuccess(pending);
    closeModal();
  };

  const inputClass =
    "w-full px-3.5 py-2.5 rounded-xl border border-[color:var(--line-strong)] bg-[color:var(--panel)] text-sm text-[color:var(--ink)] placeholder-[color:var(--muted)] focus:outline-none focus:border-[color:var(--focus)] focus:ring-1 focus:ring-[color:var(--focus)] transition disabled:opacity-60 disabled:bg-[color:var(--subtle)]";

  return createPortal(
    <div
      role="dialog"
      data-clarity-mask="true"
      aria-modal="true"
      aria-labelledby="login-dialog-title"
      className="fixed inset-0 z-[9999] flex items-center justify-center p-4 overflow-y-auto"
    >
      {/* Editorial Dimmed Backdrop */}
      <div
        className="bencho-backdrop fixed inset-0 bg-black/40 backdrop-blur-sm transition-opacity"
        onClick={dismiss}
        aria-hidden="true"
      />

      <div
        ref={dialogRef}
        tabIndex={-1}
        className="site-dialog login-dialog relative w-full max-w-md my-auto rounded-2xl border border-[color:var(--line-strong)] bg-[color:var(--panel)] p-6 sm:p-8 shadow-2xl text-[color:var(--ink)] z-10 focus:outline-none"
        onClick={(e) => e.stopPropagation()}
      >
        <LiquidGlassLayers variant="dialog" />
        <button
          type="button"
          onClick={dismiss}
          className="icon-bloom absolute right-4 top-4 grid h-9 w-9 place-items-center rounded-full text-[color:var(--muted)] hover:text-[color:var(--ink)]"
          aria-label="关闭"
        >
          <X size={18} weight="bold" />
        </button>

        <div className="mb-5">
          <h2 id="login-dialog-title" className="pr-10 text-xl font-semibold tracking-tight sm:text-2xl">
            {step === "set-password" ? "设置登录密码" : `登录 ${BRAND.name}`}
          </h2>
          <p className="mt-3 text-sm leading-relaxed text-[color:var(--muted)]">
            {step === "set-password"
              ? "设置密码后，可以用邮箱和密码登录。你也可以稍后在个人中心设置。"
              : mode === "password"
                ? "输入邮箱和登录密码。忘记密码时可以改用验证码登录。"
                : "输入邮箱获取 6 位验证码。登录后可以关注商品、设置降价提醒。"}
          </p>
        </div>

        {error && (
          <div role="alert" className="mb-4 rounded-[9px] border border-[color:var(--danger)]/30 bg-[color:var(--danger-soft)] text-[color:var(--danger)] p-3 text-xs sm:text-sm">
            {error}
          </div>
        )}

        {info && (
          <div role="status" className="mb-4 rounded-[9px] border border-[color:var(--success)]/30 bg-[color:var(--success-soft)] text-[color:var(--success)] p-3 text-xs sm:text-sm">
            {info}
          </div>
        )}

        {step === "set-password" ? (
          /* First-login password setup */
          <form onSubmit={handleSetPassword} className="space-y-4">
            <div>
              <label htmlFor="login-new-password" className="block text-xs font-semibold text-[color:var(--ink)] mb-1.5">
                登录密码
              </label>
              <input
                id="login-new-password"
                ref={newPasswordInputRef}
                type="password"
                placeholder="8-64 位，需包含字母和数字"
                autoComplete="new-password"
                maxLength={64}
                value={newPassword}
                disabled={loading}
                onChange={(e) => setNewPassword(e.target.value)}
                className={inputClass}
              />
            </div>
            <div>
              <label htmlFor="login-confirm-password" className="block text-xs font-semibold text-[color:var(--ink)] mb-1.5">
                确认密码
              </label>
              <input
                id="login-confirm-password"
                type="password"
                placeholder="再次输入登录密码"
                autoComplete="new-password"
                maxLength={64}
                value={confirmPassword}
                disabled={loading}
                onChange={(e) => setConfirmPassword(e.target.value)}
                className={inputClass}
              />
            </div>
            <div className="pt-2 space-y-2">
              <button
                type="submit"
                disabled={loading || !newPassword || !confirmPassword}
                className="button-primary tactile w-full py-2.5 rounded-xl text-sm font-semibold disabled:cursor-not-allowed disabled:opacity-50"
              >
                {loading ? "正在保存..." : "保存密码"}
              </button>
              <button
                type="button"
                onClick={handleSkipSetPassword}
                disabled={loading}
                className="w-full py-2 text-xs font-medium text-[color:var(--muted)] hover:text-[color:var(--ink)] transition text-center disabled:opacity-50"
              >
                暂不设置，直接进入
              </button>
            </div>
          </form>
        ) : (
          <>
            {/* Login mode tabs */}
            <div
              role="tablist"
              aria-label="登录方式"
              onKeyDown={event => {
                if (loading) return;
                if (!["ArrowRight", "ArrowLeft", "Home", "End"].includes(event.key)) return;
                event.preventDefault();
                let next: LoginMode = mode === "code" ? "password" : "code";
                if (event.key === "Home") next = "code";
                if (event.key === "End") next = "password";
                if (mode !== next) switchMode(next);
                event.currentTarget.querySelector<HTMLButtonElement>(`#login-tab-${next}`)?.focus();
              }}
              className="login-mode-tabs sliding-group grid grid-cols-2 gap-1 rounded-xl border border-[color:var(--line-strong)] bg-[color:var(--subtle)] p-1 mb-5"
            >
              <SlidingThumb activeKey={mode} className="rounded-lg" />
              <button
                type="button"
                role="tab"
                id="login-tab-code"
                disabled={loading}
                aria-controls="login-fields"
                tabIndex={mode === "code" ? 0 : -1}
                aria-selected={mode === "code"}
                onClick={() => switchMode("code")}
                className={`py-1.5 rounded-lg text-xs font-semibold transition ${
                  mode === "code"
                    ? "bg-[color:var(--panel)] text-[color:var(--ink)] shadow-sm"
                    : "text-[color:var(--muted)] hover:text-[color:var(--ink)]"
                }`}
              >
                验证码登录
              </button>
              <button
                type="button"
                role="tab"
                id="login-tab-password"
                disabled={loading}
                aria-controls="login-fields"
                tabIndex={mode === "password" ? 0 : -1}
                aria-selected={mode === "password"}
                onClick={() => switchMode("password")}
                className={`py-1.5 rounded-lg text-xs font-semibold transition ${
                  mode === "password"
                    ? "bg-[color:var(--panel)] text-[color:var(--ink)] shadow-sm"
                    : "text-[color:var(--muted)] hover:text-[color:var(--ink)]"
                }`}
              >
                密码登录
              </button>
            </div>

            {mode === "code" ? (
              /* Email code login form (existing flow) */
              <form key={step} id="login-fields" role="tabpanel" aria-labelledby="login-tab-code" onSubmit={step === "email" ? handleSendCode : handleVerify} className="space-y-4">
                <div>
                  <label htmlFor="login-email" className="block text-xs font-semibold text-[color:var(--ink)] mb-1.5">
                    电子邮箱
                  </label>
                  <div className="relative">
                    <input
                      id="login-email"
                      autoComplete="email"
                      ref={emailInputRef}
                      type="email"
                      placeholder="name@example.com"
                      value={email}
                      disabled={step === "code" || loading}
                      onChange={(e) => setEmail(e.target.value)}
                      className={inputClass}
                    />
                  </div>
                  {step === "code" && requestedEmailRef.current && (
                    <p className="mt-1.5 text-[11px] text-[color:var(--muted)]">
                      验证码已发送至 {requestedEmailRef.current}，请使用该邮箱收到的验证码登录。
                    </p>
                  )}
                </div>

                {step === "code" && (
                  <div>
                    <div className="flex items-center justify-between mb-1.5">
                      <label htmlFor="login-code" className="text-xs font-semibold text-[color:var(--ink)]">
                        6 位动态验证码
                      </label>
                      <button
                        type="button"
                        disabled={countdown > 0 || loading}
                        onClick={() => handleSendCode()}
                        className="text-xs font-semibold text-[color:var(--info)] hover:underline disabled:text-[color:var(--muted)] disabled:no-underline transition"
                      >
                        {countdown > 0 ? `${countdown}s 后可重新获取` : "重新获取验证码"}
                      </button>
                    </div>
                    <input
                      id="login-code"
                      inputMode="numeric"
                      autoComplete="one-time-code"
                      ref={codeInputRef}
                      type="text"
                      placeholder="123456"
                      maxLength={6}
                      value={code}
                      onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
                      className="w-full px-3.5 py-2.5 rounded-xl border border-[color:var(--line-strong)] bg-[color:var(--panel)] text-base text-[color:var(--ink)] placeholder-[color:var(--muted)] focus:outline-none focus:border-[color:var(--focus)] focus:ring-1 focus:ring-[color:var(--focus)] tracking-widest text-center font-mono font-bold transition"
                    />
                  </div>
                )}

                <div className="pt-2">
                  {step === "email" ? (
                    <button
                      type="submit"
                      disabled={loading || !email}
                      className="button-primary tactile w-full py-2.5 rounded-xl text-sm font-semibold disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {loading ? "正在发送验证码..." : "获取邮箱验证码"}
                    </button>
                  ) : (
                    <div className="space-y-2">
                      <button
                        type="submit"
                        disabled={loading || code.length !== 6}
                        className="button-primary tactile w-full py-2.5 rounded-xl text-sm font-semibold disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        {loading ? "正在验证..." : "登录 / 注册"}
                      </button>
                      <button
                        type="button"
                        onClick={handleBackToEmail}
                        disabled={loading}
                        className="w-full py-2 text-xs font-medium text-[color:var(--muted)] hover:text-[color:var(--ink)] transition text-center"
                      >
                        更换其他邮箱
                      </button>
                    </div>
                  )}
                </div>
              </form>
            ) : (
              /* Password login form */
              <form key="password" id="login-fields" role="tabpanel" aria-labelledby="login-tab-password" onSubmit={handlePasswordLogin} className="space-y-4">
                <div>
                  <label htmlFor="login-email" className="block text-xs font-semibold text-[color:var(--ink)] mb-1.5">
                    电子邮箱
                  </label>
                  <input
                    id="login-email"
                    ref={emailInputRef}
                    type="email"
                    placeholder="name@example.com"
                    autoComplete="email"
                    value={email}
                    disabled={loading}
                    onChange={(e) => setEmail(e.target.value)}
                    className={inputClass}
                  />
                </div>
                <div>
                  <label htmlFor="login-password" className="block text-xs font-semibold text-[color:var(--ink)] mb-1.5">
                    登录密码
                  </label>
                  <input
                    id="login-password"
                    ref={passwordInputRef}
                    type="password"
                    placeholder="请输入登录密码"
                    autoComplete="current-password"
                    maxLength={128}
                    value={password}
                    disabled={loading}
                    onChange={(e) => setPassword(e.target.value)}
                    className={inputClass}
                  />
                  <p className="mt-1.5 text-[11px] text-[color:var(--muted)]">
                    首次使用或忘记密码？切换到「验证码登录」，登录后可在个人中心设置新密码。
                  </p>
                </div>
                <div className="pt-2">
                  <button
                    type="submit"
                    disabled={loading || !email || !password}
                    className="button-primary tactile w-full py-2.5 rounded-xl text-sm font-semibold disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {loading ? "正在登录..." : "登录"}
                  </button>
                </div>
              </form>
            )}
          </>
        )}
      </div>
    </div>,
    document.body
  );
}
