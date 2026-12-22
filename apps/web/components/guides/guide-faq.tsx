import { SmoothAccordion } from "@/components/motion/smooth-accordion";

export type GuideFaqItem = {
  question: string;
  answer: string;
};

export function GuideFaq({ items }: { items: readonly GuideFaqItem[] }) {
  return (
    <div className="space-y-3">
      {items.map((item) => (
        <SmoothAccordion
          key={item.question}
          className="rounded-[12px] border hairline bg-[color:var(--panel)] transition-colors data-[open=true]:border-[color:var(--ink)]"
          summaryClassName="flex min-h-14 w-full items-center justify-between gap-4 px-5 py-3 text-left font-semibold"
          summary={
            <>
              <span>{item.question}</span>
              <span className="bencho-accordion-plus text-xl font-normal text-[color:var(--muted)]" aria-hidden="true">+</span>
            </>
          }
        >
          <p className="border-t hairline px-5 py-4 text-sm leading-7 text-[color:var(--muted)]">{item.answer}</p>
        </SmoothAccordion>
      ))}
    </div>
  );
}
