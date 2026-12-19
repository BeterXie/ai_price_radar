export const skillKinds = {
  benchmark: "降智检测",
  pk: "模型 PK",
  skill: "Skills 技能",
  article: "资讯与教程",
} as const;

export function contentParent(kind: string) {
  if (kind === "skill") return { name: "Skills 技能库", path: "/tools?category=skills" };
  if (kind === "benchmark" || kind === "pk") return { name: skillKinds[kind], path: "/skills?kind=" + kind };
  return { name: "AI 资讯与教程", path: "/skills" };
}
