/** 라이트/다크 테마 상태 — 위키(Vector) skin-theme 쿠키와 동기화한다. */

import { resolveInitialTheme, toggleTheme as flip } from "../theme.js";

export const theme = $state({ current: resolveInitialTheme() });

export function toggleTheme() {
  theme.current = flip(theme.current);
}
