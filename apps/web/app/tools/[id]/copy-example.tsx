"use client";

import { useState } from "react";
import { Check, Copy } from "@phosphor-icons/react";

export function CopyExample({ text }: { text: string }) {
  const [message, setMessage] = useState("复制示例");
  const Icon = message === "已复制" ? Check : Copy;
  return <button type="button" onClick={async () => {
    try {
      await navigator.clipboard.writeText(text);
      setMessage("已复制");
    } catch {
      setMessage("请选中下方文字复制");
    }
  }}>
    <Icon size={16} aria-hidden /><span aria-live="polite">{message}</span>
  </button>;
}
