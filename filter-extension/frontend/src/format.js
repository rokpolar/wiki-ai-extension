/** 숫자/표시 포맷 헬퍼. */
import { i18n } from "./i18n.svelte.js";

export function fmtNum(n) {
  if (n === null || n === undefined || Number.isNaN(n)) return "";
  const rounded = Math.round(n * 100) / 100;
  return rounded.toLocaleString(i18n.locale || "en");
}

export function fmtWithUnit(n, unit) {
  const s = fmtNum(n);
  if (!s) return "";
  return unit ? `${s}${/^[a-zA-Z%℃]/.test(unit) ? "" : ""}${unit}` : s;
}
