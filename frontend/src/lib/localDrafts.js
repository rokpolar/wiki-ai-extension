/**
 * 브라우저에만 남기는 폼 입력 백업(localStorage).
 *
 * 서버 임시저장(보관함)과 별개로, 새로고침·전송 실패 시 텍스트를 잃지 않게 한다.
 */

const PREFIX = "ai_extension_draft:";

export function saveLocalDraft(name, data) {
  try {
    localStorage.setItem(PREFIX + name, JSON.stringify(data));
  } catch {
    // 용량 초과·프라이빗 모드 등 — 백업은 실패해도 작업을 막지 않는다
  }
}

export function loadLocalDraft(name) {
  try {
    const raw = localStorage.getItem(PREFIX + name);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export function clearLocalDraft(name) {
  try {
    localStorage.removeItem(PREFIX + name);
  } catch {
    // 무시
  }
}
