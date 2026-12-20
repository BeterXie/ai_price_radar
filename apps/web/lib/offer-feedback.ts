export type QuickFeedbackKind = "out_of_stock" | "delisted" | "misclassified";

export type QuickFeedbackPayload = {
  offer_id: number;
  product_slug?: string;
  kind: "unavailable" | "misclassified";
  message: string;
};

const VALID_PRODUCT_SLUG_RE = /^[a-z0-9][a-z0-9-]*$/;

export const QUICK_FEEDBACK_OPTIONS: ReadonlyArray<{
  key: QuickFeedbackKind;
  label: string;
}> = [
  { key: "out_of_stock", label: "已无货" },
  { key: "delisted", label: "已下架" },
  { key: "misclassified", label: "分类不对" },
];

export function buildQuickFeedbackPayload(input: {
  offerId: number;
  productSlug?: string;
  kind: QuickFeedbackKind;
}): QuickFeedbackPayload {
  const slug = (input.productSlug || "").trim();
  const base: { offer_id: number; product_slug?: string } = {
    offer_id: input.offerId,
  };
  if (slug && VALID_PRODUCT_SLUG_RE.test(slug)) {
    base.product_slug = slug;
  }
  if (input.kind === "misclassified") {
    return {
      ...base,
      kind: "misclassified",
      message: "用户一键反馈：商品归属分类或套餐不匹配，请触发复审重新分类。",
    };
  }
  if (input.kind === "delisted") {
    return {
      ...base,
      kind: "unavailable",
      message: "用户一键反馈：原站跳转后商品已下架或页面不可访问，请尽快下线核验。",
    };
  }
  return {
    ...base,
    kind: "unavailable",
    message: "用户一键反馈：原站跳转后显示已无货/缺货，请尽快重新核验库存。",
  };
}

export async function submitQuickFeedback(
  apiBase: string,
  payload: QuickFeedbackPayload,
): Promise<"sent" | "limited" | "error"> {
  try {
    const response = await fetch(`${apiBase}/api/v1/reports`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (response.ok) return "sent";
    if (response.status === 429) return "limited";
    return "error";
  } catch {
    return "error";
  }
}
