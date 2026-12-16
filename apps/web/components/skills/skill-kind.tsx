import { Fire, Sparkle, Sword, TerminalWindow } from "@phosphor-icons/react";
import { skillKinds } from "@/lib/skill-kinds";

const icons = { benchmark: Fire, pk: Sword, skill: Sparkle, article: TerminalWindow };

export function SkillKind({ kind }: { kind: string }) {
  const key = Object.hasOwn(skillKinds, kind) ? kind as keyof typeof skillKinds : "skill";
  const Icon = icons[key];
  const label = skillKinds[key];
  return <span className="skill-kind"><Icon size={15} weight="bold" aria-hidden />{label}</span>;
}
