"use client";

import Image from "next/image";
import { CaretDown, Scan } from "@phosphor-icons/react";
import { useEffect, useRef, useState } from "react";
import type { AlipayPacket } from "@/lib/types";

export function ShopAlipayPacket() {
  const [packet, setPacket] = useState<(AlipayPacket & { png: string }) | null>();
  useEffect(() => {
    const request = new AbortController();
    fetch("/api/v1/alipay-packet", { cache: "no-store", signal: request.signal })
      .then((response) => response.ok ? response.json() : null)
      .then((value) => setPacket(value?.enabled && value.png ? value : null))
      .catch(() => { if (!request.signal.aborted) setPacket(null); });
    return () => request.abort();
  }, []);

  // Reserve the column before the response arrives so the shop link stays put.
  if (packet === undefined) return <div className="alipay-packet packet-pending" aria-hidden="true" />;
  if (!packet) return null;
  return <AlipayPacketCard packet={packet} png={packet.png} onError={() => setPacket(null)} />;
}

export function AlipayPacketCard({ packet, png, preview, onError }: {
  packet: AlipayPacket;
  png: string;
  preview?: boolean;
  onError?: () => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const card = useRef<HTMLElement>(null);
  useEffect(() => {
    if (expanded) card.current?.scrollIntoView({ block: "nearest" });
  }, [expanded]);

  return (
    <aside ref={card} className="alipay-packet" aria-label={packet.title} data-expanded={expanded || !!preview}>
      <div className="packet-heading">
        <span className="packet-envelope" aria-hidden="true" />
        <strong>{packet.title}</strong>
        {packet.badge && <span className="packet-badge">{packet.badge}</span>}
        {!preview && (
          <button type="button" aria-expanded={expanded} aria-controls="packet-body" onClick={() => setExpanded(!expanded)}>
            {expanded ? "收起" : "查看二维码"}<CaretDown size={14} weight="bold" aria-hidden="true" />
          </button>
        )}
      </div>
      <div id={preview ? undefined : "packet-body"} className="packet-body">
        <div className="packet-copy">
          <strong>{packet.headline}</strong>
          <p>{packet.description}</p>
        </div>
        {png ? <Image
          src={`data:image/png;base64,${png}`}
          alt="支付宝领红包二维码，非付款码"
          width={192}
          height={192}
          unoptimized
          onError={onError}
        /> : <div className="grid aspect-square w-full max-w-48 place-items-center rounded-xl border border-dashed text-sm text-[color:var(--muted)]">请上传活动二维码</div>}
        <div className="packet-scan">
          <Scan size={17} weight="bold" aria-hidden="true" />
          <span>打开支付宝扫一扫</span>
          {!preview && <span>长按保存，用支付宝识别</span>}
        </div>
        <p className="packet-note">仅用于领红包，规则以支付宝为准</p>
      </div>
    </aside>
  );
}
