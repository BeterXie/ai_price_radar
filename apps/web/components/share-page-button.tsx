"use client";

import { useState } from "react";
import { ShareNetwork } from "@phosphor-icons/react";
import { CopyWashButton } from "@/components/motion/copy-wash-button";
import { buildShareUrl } from "@/lib/share-url";

export function SharePageButton({ path }: { path: string }) {
  const url = buildShareUrl(path);
  const [fallbackUrl, setFallbackUrl] = useState("");

  return (
    <div className="min-w-0">
      <CopyWashButton
        text={url}
        label="复制分享链接"
        copiedLabel="链接已复制"
        failedLabel="请手动复制"
        icon={<ShareNetwork size={16} aria-hidden="true" />}
        iconSize={16}
        onCopied={() => setFallbackUrl("")}
        onCopyFailed={() => setFallbackUrl(url)}
        className="min-h-11 min-w-[126px] rounded-lg px-2.5 text-sm text-[color:var(--muted)] hover:text-[color:var(--ink)]"
      />
      {fallbackUrl === url ? (
        <div className="max-w-sm text-sm">
          <p role="status">浏览器未允许复制，请选择下方链接手动复制。</p>
          <input aria-label="分享链接" readOnly value={url} onFocus={(event) => event.currentTarget.select()} className="mt-2 w-full rounded border border-[color:var(--line)] bg-[color:var(--panel)] p-2" />
        </div>
      ) : null}
    </div>
  );
}
