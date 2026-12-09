export type ApiProvider = "OpenAI" | "Anthropic" | "Google";

/** Official pay-as-you-go list price in USD per 1M tokens (standard processing, no batch / fast / regional uplift). */
export type ApiModelPrice = {
  id: string;
  provider: ApiProvider;
  name: string;
  tier: "flagship" | "balanced";
  inputUsdPerM: number;
  cachedInputUsdPerM: number;
  outputUsdPerM: number;
  scope: string;
  sourceUrl: string;
  checkedAt: string;
};

const OPENAI_SOURCE = "https://developers.openai.com/api/docs/pricing";
const ANTHROPIC_SOURCE = "https://platform.claude.com/docs/en/about-claude/pricing";
const GOOGLE_SOURCE = "https://aistudio.google.com/docs/pricing";
const CHECKED_AT = "2026-12-09";

// Only models whose prices were read on the provider's own pricing page on
// CHECKED_AT. Time-limited promotional prices are intentionally excluded.
export const API_MODEL_PRICES: readonly ApiModelPrice[] = [
  { id: "gpt-6.2-astra", provider: "OpenAI", name: "GPT-6.2 Astra", tier: "flagship", inputUsdPerM: 8, cachedInputUsdPerM: 0.4, outputUsdPerM: 40, scope: "Standard，输入 ≤272K", sourceUrl: OPENAI_SOURCE, checkedAt: CHECKED_AT },
  { id: "gpt-6.2-sol", provider: "OpenAI", name: "GPT-6.2 Sol", tier: "balanced", inputUsdPerM: 2, cachedInputUsdPerM: 0.1, outputUsdPerM: 10, scope: "Standard，输入 ≤272K", sourceUrl: OPENAI_SOURCE, checkedAt: CHECKED_AT },
  { id: "claude-opus-5.5", provider: "Anthropic", name: "Claude Opus 5.5", tier: "flagship", inputUsdPerM: 4, cachedInputUsdPerM: 0.2, outputUsdPerM: 20, scope: "全球路由标准价", sourceUrl: ANTHROPIC_SOURCE, checkedAt: CHECKED_AT },
  { id: "claude-sonnet-5.5", provider: "Anthropic", name: "Claude Sonnet 5.5", tier: "balanced", inputUsdPerM: 2, cachedInputUsdPerM: 0.1, outputUsdPerM: 10, scope: "全球路由标准价", sourceUrl: ANTHROPIC_SOURCE, checkedAt: CHECKED_AT },
  { id: "gemini-4-carbon", provider: "Google", name: "Gemini 4 Carbon", tier: "flagship", inputUsdPerM: 4, cachedInputUsdPerM: 0.2, outputUsdPerM: 20, scope: "Paid Standard", sourceUrl: GOOGLE_SOURCE, checkedAt: CHECKED_AT },
  { id: "gemini-4-neon", provider: "Google", name: "Gemini 4 Neon", tier: "balanced", inputUsdPerM: 3, cachedInputUsdPerM: 0.15, outputUsdPerM: 15, scope: "Paid Standard", sourceUrl: GOOGLE_SOURCE, checkedAt: CHECKED_AT },
];

export function apiModelById(id: string | null | undefined): ApiModelPrice | undefined {
  return API_MODEL_PRICES.find((model) => model.id === id);
}
