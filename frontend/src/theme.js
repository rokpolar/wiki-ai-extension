/** AI Extension ↔ MediaWiki Vector 테마 연동 (초기값 규칙은 index.html 인라인 스크립트와 같게 유지) */
export const THEME_STORAGE_KEY = "ai-extension-theme";
const MW_COOKIE = "mwclientpreferences";

// 시스템 다크/라이트 설정을 반환합니다
export function systemTheme() {
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

// mwclientpreferences 쿠키에서 Vector skin-theme를 읽습니다
export function wikiThemeFromCookie() {
  try {
    const raw = document.cookie
      .split(";")
      .map((c) => c.trim())
      .find((c) => c.startsWith(`${MW_COOKIE}=`));
    if (!raw) return null;
    const value = decodeURIComponent(raw.slice(MW_COOKIE.length + 1));
    for (const part of value.split("!")) {
      const [key, pref] = part.split("~");
      if (key === "skin-theme") {
        if (pref === "night") return "dark";
        if (pref === "day") return "light";
      }
    }
  } catch (_) {}
  return null;
}

// 저장값·위키 쿠키·시스템 순으로 초기 테마를 결정합니다
export function resolveInitialTheme() {
  let saved = null;
  try {
    saved = localStorage.getItem(THEME_STORAGE_KEY);
  } catch {
    // 저장소를 쓸 수 없는 환경
  }
  if (saved === "light" || saved === "dark") return saved;
  return wikiThemeFromCookie() || systemTheme();
}

// 위키 skin-theme 쿠키·html 클래스를 ai-extension 테마에 맞춥니다
export function syncThemeToWiki(theme) {
  const mwValue = theme === "dark" ? "night" : "day";
  try {
    const data = {};
    const raw = document.cookie
      .split(";")
      .map((c) => c.trim())
      .find((c) => c.startsWith(`${MW_COOKIE}=`));
    if (raw) {
      const value = decodeURIComponent(raw.slice(MW_COOKIE.length + 1));
      for (const part of value.split("!")) {
        const [key, pref] = part.split("~");
        if (key && pref) data[key] = pref;
      }
    }
    data["skin-theme"] = mwValue;
    const cookie = Object.entries(data)
      .map(([k, v]) => `${k}~${v}`)
      .join("!");
    document.cookie = `${MW_COOKIE}=${encodeURIComponent(cookie)};path=/;max-age=31536000;SameSite=Lax`;
    const root = document.documentElement;
    root.classList.remove(
      "skin-theme-clientpref-night",
      "skin-theme-clientpref-day",
      "skin-theme-clientpref-os"
    );
    root.classList.add(`skin-theme-clientpref-${mwValue}`);
  } catch (_) {}
}

// document data-theme·localStorage·(선택) 위키 쿠키에 테마를 적용합니다
export function applyTheme(theme, { syncWiki = false } = {}) {
  document.documentElement.dataset.theme = theme;
  try {
    localStorage.setItem(THEME_STORAGE_KEY, theme);
  } catch {
    // 저장소를 쓸 수 없어도 화면에는 적용한다
  }
  if (syncWiki) syncThemeToWiki(theme);
  return theme;
}

// 라이트/다크를 토글하고 위키와 동기화합니다
export function toggleTheme(current) {
  const next = current === "dark" ? "light" : "dark";
  applyTheme(next, { syncWiki: true });
  return next;
}
