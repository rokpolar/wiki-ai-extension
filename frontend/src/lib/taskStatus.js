/**
 * 작업 진행 상태를 사용자에게 보여줄 형태로 바꾼다.
 *
 * 서버는 Celery 상태(PENDING/STARTED/RETRY/SUCCESS/FAILURE)와 단계 이름(step)을 주고,
 * 여기서 진행률·배지·안내 문구로 옮긴다.
 */

// 단계별 진행률(%) — 서버가 보고한 step 기준
const STEP_PROGRESS = {
  start: 8,
  validate: 14,
  url_fetch: 22,
  fetch_page: 24,
  templatedata: 28,
  dc_fetch: 26,
  dc_parse: 38,
  dc_images: 48,
  ai_extract: 66,
  ai_transform: 68,
  ai_append: 68,
  wiki_upload: 86,
  done: 100,
  failed: 100,
  timeout: 100,
  error: 100
};

// 단계별 사용자 안내 문구
const STEP_MESSAGES = {
  start: "작업을 시작합니다...",
  validate: "입력 내용을 확인하고 있습니다...",
  url_fetch: "URL을 불러오고 있습니다...",
  fetch_page: "위키 문서를 불러오고 있습니다...",
  templatedata: "틀 정보를 확인하고 있습니다...",
  dc_fetch: "게시글을 불러오고 있습니다...",
  dc_parse: "게시글을 분석하고 있습니다...",
  dc_images: "이미지를 처리하고 있습니다...",
  ai_extract: "AI가 문서 내용을 작성하고 있습니다...",
  ai_transform: "AI가 위키 형식으로 변환하고 있습니다...",
  ai_append: "AI가 문서를 수정하고 있습니다...",
  wiki_upload: "위키에 업로드하고 있습니다...",
  done: "완료되었습니다"
};

// Celery 상태별 사용자 안내 문구 (실패는 화면마다 달라 별도 처리)
const CELERY_STATUS_MESSAGES = {
  SUCCESS: "작업이 완료되었습니다",
  PENDING: "작업을 준비하고 있습니다...",
  STARTED: "문서 생성을 시작했습니다...",
  RETRY: "일시적인 오류가 있어 다시 시도하고 있습니다..."
};

const BADGE_BY_STATUS = {
  SUCCESS: "완료",
  FAILURE: "실패",
  RETRY: "재시도"
};
const DEFAULT_BADGE = "진행 중";

export const MODEL_SWITCH_MESSAGE = "모델을 변경합니다";

// 빈 작업 상태 객체를 생성합니다
export function createEmptyStatus() {
  return {
    visible: false,
    text: "대기 중...",
    level: "info",
    badge: "대기",
    progress: 0,
    logs: [],
    result: null,
    wikiUrl: "",
    wikiLabel: "위키 편집 화면 열기",
    sourceUrl: "",
    failure: "",
    queueId: ""
  };
}

// 작업 단계·상태에 따른 진행률을 반환합니다
export function progressFor(data) {
  if (data.status === "SUCCESS" || data.status === "FAILURE") return 100;
  return STEP_PROGRESS[data.step] || (data.status === "PENDING" ? 4 : 18);
}

// 상태 배지 문구를 반환합니다
export function badgeFor(status) {
  return BADGE_BY_STATUS[status] || DEFAULT_BADGE;
}

/**
 * 사용자에게 보여줄 작업 상태 문구를 반환합니다.
 * 실패 문구는 화면(생성/수정/import)마다 다르므로 failureMessage로 받는다.
 */
export function userStatusText(data, failureMessage) {
  if (data.status === "FAILURE") return failureMessage;
  if (CELERY_STATUS_MESSAGES[data.status]) return CELERY_STATUS_MESSAGES[data.status];
  if (data.step === "model_switch" || data.message === MODEL_SWITCH_MESSAGE) {
    return MODEL_SWITCH_MESSAGE;
  }
  return STEP_MESSAGES[data.step] || "처리 중입니다...";
}
