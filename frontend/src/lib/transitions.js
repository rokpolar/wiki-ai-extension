/** 화면 전환 애니메이션 — 메뉴 이동 방향에 맞춰 스와이프처럼 보이게 한다. */

import { cubicOut } from "svelte/easing";

// prefers-reduced-motion이면 애니메이션을 끈다 (0ms)
export const motionDuration =
  typeof window !== "undefined" &&
  window.matchMedia("(prefers-reduced-motion: reduce)").matches
    ? 0
    : 280;

// 화면 폭의 몇 %만큼 밀려 들어오는지
const SLIDE_PERCENT = 12;

export function swipeIn(_node, { direction = 1, duration = 300 }) {
  const sign = direction >= 0 ? 1 : -1;
  return {
    duration,
    easing: cubicOut,
    css: (t) =>
      `transform: translate3d(${(1 - t) * sign * SLIDE_PERCENT}%, 0, 0); opacity: ${t};`
  };
}

export function swipeOut(_node, { direction = 1, duration = 300 }) {
  const sign = direction >= 0 ? 1 : -1;
  return {
    duration,
    easing: cubicOut,
    css: (_t, u) =>
      `transform: translate3d(${(u - 1) * sign * SLIDE_PERCENT}%, 0, 0); opacity: ${u};`
  };
}
