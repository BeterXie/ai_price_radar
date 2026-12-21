"use client";

import { useState } from "react";
import { ImageSquare, Gift } from "@phosphor-icons/react";
import type { AlipayPacket } from "@/lib/types";
import { cropPacketPng } from "@/lib/alipay-packet-crop";
import { AlipayPacketCard } from "./alipay-packet";

export type PacketSettings = { alipay_packet: AlipayPacket; alipay_packet_png: string };

export function AlipayPacketSettings({ initial, adminKey, adsEnabled }: {
  initial: PacketSettings;
  adminKey: string;
  adsEnabled: boolean;
}) {
  const [saved, setSaved] = useState(initial);
  const [draft, setDraft] = useState(initial.alipay_packet);
  const [png, setPng] = useState(initial.alipay_packet_png);
  const [busy, setBusy] = useState<"reading" | "saving" | null>(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  function update(patch: Partial<AlipayPacket>) {
    setDraft({ ...draft, ...patch });
    setMessage("");
    setError("");
  }

  async function replaceImage(file: File) {
    setBusy("reading");
    setError("");
    setMessage("");
    try {
      setPng(await cropPacketPng(file));
      setMessage("已裁出二维码。请用支付宝扫描预览图，核对活动后再保存。");
    } catch (e) {
      setError(e instanceof Error ? e.message : "无法识别二维码，已保留原图。");
    } finally {
      setBusy(null);
    }
  }

  async function save() {
    setBusy("saving");
    setMessage("");
    setError("");
    try {
      const response = await fetch("/api/v1/admin/settings", {
        method: "PATCH",
        headers: { "Content-Type": "application/json", "X-Admin-Key": adminKey },
        body: JSON.stringify({
          alipay_packet: draft,
          ...(png !== saved.alipay_packet_png && { alipay_packet_png: png }),
        }),
      });
      if (!response.ok) throw new Error();
      const data: PacketSettings = await response.json();
      if (!data.alipay_packet || typeof data.alipay_packet_png !== "string") throw new Error();
      setSaved(data);
      setDraft(data.alipay_packet);
      setPng(data.alipay_packet_png);
      setMessage("已保存。前台有短时缓存，请稍后刷新查看。");
    } catch {
      setError("保存失败。请检查管理密钥和网络后重试，草稿已保留。");
    } finally {
      setBusy(null);
    }
  }

  return (
    <section className="data-table-frame overflow-hidden border border-[color:var(--line-strong)] bg-[color:var(--panel)]" aria-label="支付宝红包设置">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b hairline bg-[color:var(--subtle)] px-5 py-4">
        <h2 className="flex items-center gap-2 text-base font-semibold"><Gift size={19} aria-hidden="true" />支付宝红包</h2>
        <span className="text-sm text-[color:var(--muted)]">{saved.alipay_packet.enabled && adsEnabled ? "已开启" : "未展示"}</span>
      </header>
      <div className="grid items-start gap-6 p-5 lg:grid-cols-[minmax(0,1fr)_268px]">
        <fieldset disabled={busy !== null} className="min-w-0 space-y-4 text-sm">
          <label className="flex min-h-11 cursor-pointer items-center gap-2 font-semibold">
            <input type="checkbox" role="switch" className="h-5 w-5" checked={draft.enabled} onChange={(e) => update({ enabled: e.target.checked })} />
            在主站的第三方店铺风险提示中展示
          </label>
          {!adsEnabled && <p className="text-[color:var(--warning)]">广告栏位总开关已关闭，开启后红包才会展示。</p>}
          <div className="grid gap-3 sm:grid-cols-2">
            <label>活动名称<input className="field mt-1" maxLength={12} value={draft.title} onChange={(e) => update({ title: e.target.value })} /></label>
            <label>角标（选填）<input className="field mt-1" maxLength={8} value={draft.badge} onChange={(e) => update({ badge: e.target.value })} /></label>
          </div>
          <label className="block">主标题<input className="field mt-1" maxLength={32} value={draft.headline} onChange={(e) => update({ headline: e.target.value })} /></label>
          <label className="block">活动说明<textarea className="field mt-1" rows={3} maxLength={100} value={draft.description} onChange={(e) => update({ description: e.target.value })} /></label>
          <div className="flex flex-wrap items-center gap-3">
            <label className="button-secondary relative min-h-11 overflow-hidden focus-within:outline-2">
              <ImageSquare size={18} aria-hidden="true" />{busy === "reading" ? "正在识别…" : "更换二维码"}
              <input className="absolute inset-0 w-full cursor-pointer opacity-0" type="file" accept="image/png,image/jpeg,image/webp" onChange={(event) => {
                const file = event.target.files?.[0];
                event.target.value = "";
                if (file) void replaceImage(file);
              }} />
            </label>
            <span className="text-xs text-[color:var(--muted)]">可选完整海报，自动裁出二维码。支持 PNG、JPG、WebP，最大 8 MB。</span>
          </div>
          <p className="text-sm leading-6 text-[color:var(--muted)]">请用支付宝扫码核对活动，并确认适用商户、充值抵扣条件与文案一致。请勿上传收款码。</p>
          <div className="flex flex-wrap items-center gap-3">
            <button type="button" className="button-primary min-h-11" onClick={save}
              disabled={!draft.title.trim() || !draft.headline.trim() || !draft.description.trim() || (draft.enabled && !png)}>
              {busy === "saving" ? "正在保存…" : "保存红包设置"}
            </button>
            <button type="button" className="button-secondary min-h-11" onClick={() => {
              update(saved.alipay_packet);
              setPng(saved.alipay_packet_png);
            }}>撤销修改</button>
          </div>
          {draft.enabled && !png && <p className="text-[color:var(--warning)]">开启前请先上传红包二维码。</p>}
          {error && <p role="alert" className="text-[color:var(--danger)]">{error}</p>}
          {message && <p role="status" className="text-[color:var(--success)]">{message}</p>}
        </fieldset>
        <div className="mx-auto w-full max-w-[268px]">
          <p className="mb-2 text-sm text-[color:var(--muted)]">活动预览</p>
          <AlipayPacketCard packet={draft} png={png} preview />
        </div>
      </div>
    </section>
  );
}
