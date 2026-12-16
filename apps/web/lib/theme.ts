export const THEME_COOKIE = "pricememo-theme";
export type ThemeMode = "system" | "light" | "dark";

// Resolve the existing preference before the first paint. No cookie means system.
export const themeInitScript = `{
  const root = document.documentElement;
  let mode = "system";
  try {
    const saved = document.cookie.split(/;\\s*/).find(item => item.startsWith("${THEME_COOKIE}="))?.split("=")[1];
    if (saved === "light" || saved === "dark") mode = saved;
  } catch {}
  root.dataset.themeMode = mode;
  if (mode === "system") root.dataset.theme = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  else root.dataset.theme = mode;
}`;
