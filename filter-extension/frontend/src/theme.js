/** filter-extension 테마 (ai-extension과 동일한 팔레트/동작). */
export const THEME_STORAGE_KEY = "filter-extension-theme";

export function systemTheme() {
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

export function resolveInitialTheme() {
  const saved = localStorage.getItem(THEME_STORAGE_KEY);
  if (saved === "light" || saved === "dark") return saved;
  return systemTheme();
}

export function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  localStorage.setItem(THEME_STORAGE_KEY, theme);
  return theme;
}

export function toggleTheme(current) {
  return applyTheme(current === "dark" ? "light" : "dark");
}

export function initThemeEarly() {
  applyTheme(resolveInitialTheme());
}
