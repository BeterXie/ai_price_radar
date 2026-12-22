"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Megaphone, X, ArrowRight, CaretDown } from "@phosphor-icons/react";
import { SmoothAccordion } from "@/components/motion/smooth-accordion";
import type { SiteNotice } from "@/lib/types";
import { safeNoticeLink } from "@/lib/safe-url";

export const DISMISS_KEY_PREFIX = "apr:notice:dismissed:";

/**
 * Stable identity for the *version* of a notice. Admins often keep the same
 * title while updating the body or link, so dismissing must be keyed on the
 * whole content, not on a title prefix — otherwise users who closed the old
 * version would never see the update.
 */
export function noticeVersionKey(notice: SiteNotice): string {
  const parts = [
    notice.badge ?? "",
    notice.title ?? "",
    notice.content ?? "",
    notice.link_url ?? "",
    notice.link_text ?? "",
  ];
  const raw = parts.join("\u0000");
  // Compact, dependency-free hash; collisions across notice versions are
  // acceptable here because a miss only re-shows the notice once.
  let hash = 5381;
  for (let index = 0; index < raw.length; index += 1) {
    hash = ((hash << 5) + hash) ^ raw.charCodeAt(index);
    hash |= 0;
  }
  return `${(hash >>> 0).toString(36)}-${raw.length}`;
}

/**
 * Dismissals are keyed per notice version in sessionStorage so closing the
 * notice only hides it for the current browsing session. When the user re-enters
 * the website after closing the browser / page, the notice displays again.
 */
export function pruneStaleDismissKeys(currentKey: string): void {
  try {
    const stale: string[] = [];
    for (let index = 0; index < sessionStorage.length; index += 1) {
      const key = sessionStorage.key(index);
      if (key && key.startsWith(DISMISS_KEY_PREFIX) && key !== currentKey) {
        stale.push(key);
      }
    }
    stale.forEach((key) => sessionStorage.removeItem(key));
  } catch {
    // Storage might be disabled; pruning is best-effort.
  }
}

export function SiteNoticePrompt({ notice }: { notice?: SiteNotice | null }) {
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    if (!notice || !notice.enabled || !notice.title) {
      setVisible(false);
      return;
    }
    const dismissedKey = `${DISMISS_KEY_PREFIX}${noticeVersionKey(notice)}`;
    try {
      // Clean up any historical permanent localStorage dismissals
      for (let index = localStorage.length - 1; index >= 0; index -= 1) {
        const key = localStorage.key(index);
        if (key && key.startsWith(DISMISS_KEY_PREFIX)) {
          localStorage.removeItem(key);
        }
      }
    } catch {
      // Storage might be disabled
    }

    try {
      pruneStaleDismissKeys(dismissedKey);
      if (sessionStorage.getItem(dismissedKey)) {
        setVisible(false);
        return;
      }
      setVisible(true);
    } catch {
      setVisible(true);
    }
  }, [notice]);

  const dismiss = () => {
    try {
      if (notice) {
        const dismissedKey = `${DISMISS_KEY_PREFIX}${noticeVersionKey(notice)}`;
        sessionStorage.setItem(dismissedKey, "1");
        pruneStaleDismissKeys(dismissedKey);
      }
    } catch {
      // Storage might be disabled
    }
    setVisible(false);
  };

  if (!visible || !notice?.enabled || !notice?.title) return null;
  const noticeLink = safeNoticeLink(notice.link_url);

  const linkLabel = <>{notice.link_text}<ArrowRight size={14} aria-hidden="true" /></>;
  return (
    <aside aria-label="网站重要通知" className="site-notice">
      <div>
        {notice.content?.trim() ? (
          <SmoothAccordion
            className="site-notice-disclosure min-w-0"
            summaryClassName="site-notice-trigger"
            summary={
              <>
                <Megaphone size={17} weight="fill" aria-hidden="true" />
                <span>{notice.badge}</span>
                <strong>{notice.title}</strong>
                <CaretDown size={14} className="bencho-accordion-chevron" aria-hidden="true" />
              </>
            }
          >
            <p>{notice.content}</p>
          </SmoothAccordion>
        ) : (
          <div className="notice-title">
            <Megaphone size={17} weight="fill" aria-hidden="true" />
            <span>{notice.badge}</span>
            <strong>{notice.title}</strong>
          </div>
        )}
        {noticeLink && notice.link_text && (noticeLink.isExternal
          ? <a href={noticeLink.href} target="_blank" rel="noopener noreferrer">{linkLabel}</a>
          : <Link href={noticeLink.href}>{linkLabel}</Link>)}
        <button type="button" onClick={dismiss} aria-label="关闭通知">
          <X size={16} weight="bold" aria-hidden="true" />
        </button>
      </div>
    </aside>
  );
}
