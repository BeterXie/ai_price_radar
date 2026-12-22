"use client";

import { useId, useState, type ReactNode } from "react";

/**
 * Bencho Interruptible CSS Grid Accordion (`grid-template-rows: 0fr -> 1fr`).
 * Zero JS height measurement, 100% interruptible on rapid double-clicks,
 * accessible button trigger with `aria-expanded` & `aria-controls`.
 */
export function SmoothAccordion({
  open: controlledOpen,
  defaultOpen = false,
  onOpenChange,
  summary,
  summaryClassName = "",
  className = "",
  panelClassName = "",
  children,
}: {
  open?: boolean;
  defaultOpen?: boolean;
  onOpenChange?: (next: boolean) => void;
  summary: ReactNode;
  summaryClassName?: string;
  className?: string;
  panelClassName?: string;
  children: ReactNode;
}) {
  const [uncontrolledOpen, setUncontrolledOpen] = useState(defaultOpen);
  const open = controlledOpen !== undefined ? controlledOpen : uncontrolledOpen;
  const panelId = useId();

  const toggle = () => {
    const next = !open;
    if (controlledOpen === undefined) setUncontrolledOpen(next);
    onOpenChange?.(next);
  };

  return (
    <div className={`bencho-accordion-wrap ${className}`.trim()} data-open={open ? "true" : "false"}>
      <button
        type="button"
        className={`bencho-accordion-trigger ${summaryClassName}`.trim()}
        aria-expanded={open}
        aria-controls={panelId}
        onClick={toggle}
      >
        {summary}
      </button>
      <div id={panelId} className="bencho-accordion" data-open={open ? "true" : "false"} inert={!open || undefined}>
        <div className={`bencho-accordion-inner ${panelClassName}`.trim()}>{children}</div>
      </div>
    </div>
  );
}
