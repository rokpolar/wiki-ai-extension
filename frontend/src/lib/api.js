/**
 * AI Extension API 호출 유틸.
 *
 * 앱은 위키 아래 하위 경로(`/ai-extension` 등)에 마운트될 수 있으므로
 * 모든 요청 경로에 베이스 경로를 붙여야 한다.
 */

// index.html의 인라인 스크립트가 모듈 로드 전에 채워 준다
const BASE = window.AI_EXTENSION_BASE || window.WIKI_AI_EXTENSION_BASE || "";

export const base = BASE;

// 베이스 경로를 붙여 API·페이지 URL을 만듭니다
export function aiExtensionUrl(path) {
  const normalized = path.startsWith("/") ? path : `/${path}`;
  return `${BASE}${normalized}`;
}

/**
 * JSON 응답을 받아 { ok, status, data }로 돌려줍니다.
 * 본문이 JSON이 아니면 예외를 던집니다(호출부 catch에서 처리).
 */
export async function fetchJson(path, init) {
  const response = await fetch(aiExtensionUrl(path), init);
  const data = await response.json();
  return { ok: response.ok, status: response.status, data };
}

/** fetchJson과 같지만 본문이 JSON이 아니면 빈 객체로 취급합니다. */
export async function fetchJsonOrEmpty(path, init) {
  const response = await fetch(aiExtensionUrl(path), init);
  const data = await response.json().catch(() => ({}));
  return { ok: response.ok, status: response.status, data };
}

// 서버 오류 응답에서 사용자에게 보여줄 문구를 고릅니다
export function errorMessage(data, fallback) {
  return (data && (data.error || data.detail)) || fallback;
}
