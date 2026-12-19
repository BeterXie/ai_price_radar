import { NEWS_PATH, SKILLS_CATEGORY_HREF } from "./mobile-tabbar";

export const skillKinds = {
  benchmark: "降智检测",
  pk: "模型 PK",
  skill: "Skills 技能",
  article: "资讯与教程",
} as const;

export function contentParent(kind: string) {
  if (kind === "skill") return { name: "Skills 技能库", path: SKILLS_CATEGORY_HREF };
  if (kind === "benchmark" || kind === "pk") return { name: skillKinds[kind], path: NEWS_PATH + "?kind=" + kind };
  return { name: "AI 资讯与教程", path: NEWS_PATH };
}
