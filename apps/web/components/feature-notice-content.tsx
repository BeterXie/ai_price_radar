"use client";

import Link from "next/link";
import { ArrowRight, Flask, Sparkle, X } from "@phosphor-icons/react";
import type { FeatureNoticeInput } from "@/lib/feature-notice";
import { safeNoticeLink } from "@/lib/safe-url";

export function FeatureNoticeContent({ notice, onDismiss, onDismissAnimated, preview = false, titleId = "feature-dialog-title" }: {
  notice: FeatureNoticeInput; onDismiss?: () => void; onDismissAnimated?: () => void; preview?: boolean; titleId?: string;
}) {
  return <>
    <div className="flex items-center justify-between gap-3">
      <span className="inline-flex items-center gap-2 text-sm font-semibold text-[color:var(--muted)]">
        <Flask size={19} aria-hidden />{notice.badge}
      </span>
      {!preview && <button type="button" onClick={onDismissAnimated} aria-label="关闭更新提示" className="icon-bloom"><X size={19} aria-hidden /></button>}
    </div>
    <h2 id={titleId} className="mt-3 text-xl font-semibold sm:text-2xl">{notice.title || "消息标题"}</h2>
    {notice.content && <p className="mt-3 text-sm leading-6 whitespace-pre-line text-[color:var(--muted)]">{notice.content}</p>}
    {notice.highlights.length > 0 && <div className="feature-highlights">
      {notice.highlights.map((item, index) => <div key={index}>
        {index === 0 ? <Flask size={20} aria-hidden /> : <Sparkle size={20} aria-hidden />}
        <div><h3>{item.title}</h3><p>{item.content}</p></div>
      </div>)}
    </div>}
    <div className="mt-5 flex flex-col gap-2">
      {notice.actions.map((action, index) => {
        const link = safeNoticeLink(action.url);
        if (!link || !action.label) return null;
        const className = index === 0 ? "button-primary" : "button-secondary";
        const content = <>{action.label}{index === 0 && <ArrowRight size={16} aria-hidden />}</>;
        if (preview) return <span key={index} className={className}>{content}</span>;
        return link.isExternal
          ? <a key={index} href={link.href} target="_blank" rel="noopener noreferrer" className={className} onClick={onDismiss}>{content}</a>
          : <Link key={index} href={link.href} className={className} onClick={onDismiss}>{content}</Link>;
      })}
      {!preview && <button type="button" onClick={onDismissAnimated} className="text-sm text-[color:var(--muted)]">关闭提示</button>}
    </div>
  </>;
}
