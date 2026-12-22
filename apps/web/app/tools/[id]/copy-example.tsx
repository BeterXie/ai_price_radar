"use client";

import { CopyWashButton } from "@/components/motion/copy-wash-button";

export function CopyExample({ text }: { text: string }) {
  return (
    <CopyWashButton
      text={text}
      label="复制示例"
      copiedLabel="已复制"
      failedLabel="请选中下方文字复制"
      iconSize={16}
      className="min-w-[96px] rounded-lg px-2.5 py-1.5"
    />
  );
}
