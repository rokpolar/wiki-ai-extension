/**
 * 브라우저에만 남기는 폼 입력 백업(localStorage).
 *
 * 서버 임시저장(보관함)과는 별개로, 새로고침·전송 실패 시 텍스트를 잃지 않도록
 * 화면별 마지막 입력을 저장한다. 이미지는 저장하지 않는다.
 */

import { ROUTE_APPEND, ROUTE_DCIMPORT, ROUTE_HOME } from "./routes.js";

const DRAFT_PREFIX = "ai_extension_draft:";

// 화면 → localStorage 백업 이름
export const LOCAL_DRAFT_BY_ROUTE = {
  [ROUTE_HOME]: "generate",
  [ROUTE_APPEND]: "append",
  [ROUTE_DCIMPORT]: "dcimport"
};

function draftKey(name) {
  return `${DRAFT_PREFIX}${name}`;
}

// 폼 입력을 localStorage에 저장합니다
export function saveLocalDraft(name, data) {
  try {
    localStorage.setItem(draftKey(name), JSON.stringify(data));
  } catch (_) {
    // 용량 초과·프라이빗 모드 등 — 백업은 실패해도 작업을 막지 않는다
  }
}

// localStorage에서 저장된 입력을 불러옵니다
export function loadLocalDraft(name) {
  try {
    const raw = localStorage.getItem(draftKey(name));
    return raw ? JSON.parse(raw) : null;
  } catch (_) {
    return null;
  }
}

// 저장된 입력을 삭제합니다
export function clearLocalDraft(name) {
  localStorage.removeItem(draftKey(name));
}
