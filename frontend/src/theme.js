/**
 * 라이트/다크 테마 — 위키(Vector)의 skin-theme 설정을 따른다.
 *
 * 위키 상단 바에서 바꾼 설정은 mwclientpreferences 쿠키에 남으므로 그 값을 먼저 보고,
 * 없으면 시스템 설정을 쓴다. 첫 페인트 전 적용은 index.html의 인라인 스크립트가 같은 규칙으로 한다.
 */

const MW_COOKIE = "mwclientpreferences";

export function systemTheme() {
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

/** mwclientpreferences 쿠키의 skin-theme 값 ("night" → dark, "day" → light). "os"나 없음이면 null. */
export function wikiThemeFromCookie(cookie = document.cookie) {
  const match = cookie.match(new RegExp(`(?:^|;\\s*)${MW_COOKIE}=([^;]*)`));
  if (!match) return null;
  let value = "";
  try {
    value = decodeURIComponent(match[1]);
  } catch {
    return null;
  }
  const pref = value.match(/(?:^|!)skin-theme~(night|day)(?:!|$)/);
  if (!pref) return null;
  return pref[1] === "night" ? "dark" : "light";
}

export function resolveTheme() {
  return wikiThemeFromCookie() || systemTheme();
}

export function applyTheme(theme = resolveTheme()) {
  document.documentElement.dataset.theme = theme;
  return theme;
}
