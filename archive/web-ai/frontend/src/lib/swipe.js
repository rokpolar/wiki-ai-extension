/**
 * 좌우 스와이프 제스처 판정.
 *
 * 폼 조작(입력·버튼·드래그)과 겹치지 않도록 시작 지점을 걸러내고,
 * 가로 이동이 충분히 크고 세로 이동보다 우세할 때만 이동으로 인정한다.
 */

// 이동으로 인정하는 최소 가로 이동 거리(px)
const SWIPE_THRESHOLD = 56;
// 가로 이동이 세로 이동보다 이 배수 이상이어야 좌우 스와이프로 본다
const HORIZONTAL_RATIO = 1.2;

// 스와이프 시작을 무시할 요소 (폼 조작·목록 클릭과 충돌 방지)
const IGNORED_SELECTOR = "input, textarea, select, button, a, label, .suggestions, .image-thumb";

// 스와이프 제스처가 폼 조작과 겹치지 않도록 시작 지점을 검사합니다
export function isSwipeTarget(target) {
  if (!(target instanceof Element)) return false;
  return !target.closest(IGNORED_SELECTOR);
}

/**
 * 터치 시작·종료 좌표로 이동 방향을 판정합니다.
 * 이동으로 볼 수 없으면 0, 다음 화면은 1, 이전 화면은 -1을 반환합니다.
 */
export function swipeDirection(startX, startY, endX, endY) {
  const dx = endX - startX;
  const dy = endY - startY;
  if (Math.abs(dx) < SWIPE_THRESHOLD) return 0;
  if (Math.abs(dx) < Math.abs(dy) * HORIZONTAL_RATIO) return 0;
  return dx < 0 ? 1 : -1;
}
