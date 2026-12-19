import Image from "next/image";
import { MagnifyingGlass, PresentationChart } from "@phosphor-icons/react/ssr";
import type { AiTool } from "@/lib/ai-tools";
import {
  SiDeepl, SiElevenlabs, SiFigma, SiGithubcopilot, SiGrammarly, SiN8n, SiNotion,
  SiPerplexity, SiReplit, SiSemanticscholar, SiSuno, SiV0,
} from "@icons-pack/react-simple-icons";
import { AppMark } from "@/components/platform-icon";

const ICONS: Record<string, typeof SiNotion> = {
  copilot: SiGithubcopilot, v0: SiV0, replit: SiReplit, figma: SiFigma,
  suno: SiSuno, elevenlabs: SiElevenlabs, notion: SiNotion, deepl: SiDeepl,
  grammarly: SiGrammarly, perplexity: SiPerplexity, scholar: SiSemanticscholar, n8n: SiN8n,
};
const COLOR_MARKS = ["deepseek", "doubao", "kimi", "qwen", "jimeng", "kling", "dify"];

export function ToolMark({ tool }: { tool: AiTool }) {
  if (tool.brand) return <AppMark platform={tool.brand} />;
  const Icon = ICONS[tool.id];
  const file = tool.id + (COLOR_MARKS.includes(tool.id) ? "-color.svg" : ".svg");
  if (Icon) return <span className="ai-mark" data-tool={tool.id} aria-hidden="true"><Icon size={25} /></span>;
  if (tool.id === "aippt") return <span className="ai-mark" data-tool={tool.id} aria-hidden="true"><PresentationChart size={26} weight="fill" /></span>;
  if (tool.id === "metaso") return <span className="ai-mark" data-tool={tool.id} aria-hidden="true"><MagnifyingGlass size={25} weight="bold" /></span>;
  return <span className="ai-mark" data-tool={tool.id} aria-hidden="true">
    <Image src={"/brand/tools/" + file} width={28} height={28} unoptimized alt="" />
  </span>;
}
