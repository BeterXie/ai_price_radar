"use client";

import { useRouter } from "next/navigation";
import { WarningCircle } from "@phosphor-icons/react";
import { SKILLS_CATEGORY_HREF, TOOLS_PATH } from "@/lib/mobile-tabbar";

export default function ToolsError({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  const router = useRouter();
  return (
    <main id="main-content" className="shell py-16">
      <section className="max-w-2xl border-y border-[color:var(--line-strong)] py-10" role="alert">
        <WarningCircle size={28} className="text-[color:var(--danger)]" aria-hidden="true" />
        <h1 className="mt-4 text-2xl font-semibold">AI 工具暂时无法读取</h1>
        <p className="mt-3 text-sm leading-6 text-[color:var(--muted)]">服务暂时不可用，不代表当前筛选没有结果。</p>
        <div className="mt-6 flex flex-wrap gap-3">
          <button type="button" onClick={reset} className="button-primary tactile">重新读取</button>
          <button type="button" onClick={() => router.push(SKILLS_CATEGORY_HREF)} className="button-secondary tactile">打开 Skills 技能库</button>
          <a href={TOOLS_PATH} className="button-secondary tactile">AI 工具目录</a>
        </div>
      </section>
    </main>
  );
}
