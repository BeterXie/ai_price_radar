"use client";

import { createContext, useContext, useEffect, type Dispatch, type SetStateAction } from "react";

// Skill details share /skills/[slug] with news. The loaded record determines
// the parent navigation without an extra request or a hard-coded slug list.
export const SkillNavigation = createContext<Dispatch<SetStateAction<string | null>> | null>(null);

export function useSkillNavigation(kind: string, slug: string) {
  const setPath = useContext(SkillNavigation);
  useEffect(() => {
    if (!setPath || kind !== "skill") return;
    const path = "/skills/" + encodeURIComponent(slug);
    setPath(path);
    return () => setPath(current => current === path ? null : current);
  }, [setPath, kind, slug]);
}
