/**
 * 작업 진행 상태를 사용자에게 보여줄 형태로 바꾼다 (순수 함수).
 *
 * 서버는 Celery 상태(PENDING/STARTED/PROGRESS/RETRY/SUCCESS/FAILURE)와 단계 이름(step)을 주고,
 * 여기서 진행률·배지·안내 문구로 옮긴다.
 */

// 단계별 진행률(%) — 서버가 보고한 step 기준
const STEP_PROGRESS = {
  start: 8,
  validate: 14,
  fetch_page: 24,
  dc_fetch: 26,
  templatedata: 28,
  dc_parse: 38,
  dc_images: 48,
  ai_extract: 66,
  ai_transform: 68,
  ai_append: 68,
  model_switch: 70,
  wiki_upload: 86,
  done: 100
};

const STEP_MESSAGES = {
  start: "작업을 시작합니다...",
  validate: "입력 내용을 확인하고 있습니다...",
  fetch_page: "위키 문서를 불러오고 있습니다...",
  templatedata: "틀 정보를 확인하고 있습니다...",
  dc_fetch: "게시글을 불러오고 있습니다...",
  dc_parse: "게시글을 분석하고 있습니다...",
  dc_images: "이미지를 처리하고 있습니다...",
  ai_extract: "AI가 문서 내용을 작성하고 있습니다...",
  ai_transform: "AI가 위키 형식으로 변환하고 있습니다...",
  ai_append: "AI가 문서를 수정하고 있습니다...",
  model_switch: "모델을 변경합니다",
  wiki_upload: "위키에 업로드하고 있습니다...",
  done: "완료되었습니다"
};

const STATUS_MESSAGES = {
  SUCCESS: "작업이 완료되었습니다",
  PENDING: "작업을 준비하고 있습니다...",
  STARTED: "문서 생성을 시작했습니다...",
  RETRY: "일시적인 오류가 있어 다시 시도하고 있습니다..."
};

const BADGES = { SUCCESS: "완료", FAILURE: "실패", RETRY: "재시도" };

export const TERMINAL_STATUSES = new Set(["SUCCESS", "FAILURE"]);

export function createEmptyStatus() {
  return {
    visible: false,
    text: "대기 중...",
    level: "info",
    badge: "대기",
    progress: 0,
    wikiUrl: "",
    wikiLabel: "",
    sourceUrl: "",
    failure: ""
  };
}

export function progressFor(data) {
  if (TERMINAL_STATUSES.has(data.status)) return 100;
  return STEP_PROGRESS[data.step] || (data.status === "PENDING" ? 4 : 18);
}

export function badgeFor(status) {
  return BADGES[status] || "진행 중";
}

/** 작업 상태 문구. 실패 문구는 화면마다 다르므로 failureMessage로 받는다. */
export function statusText(data, failureMessage) {
  if (data.status === "FAILURE") return failureMessage;
  if (data.step === "model_switch") return STEP_MESSAGES.model_switch;
  if (data.status === "PROGRESS") return STEP_MESSAGES[data.step] || "처리 중입니다...";
  return STATUS_MESSAGES[data.status] || STEP_MESSAGES[data.step] || "처리 중입니다...";
}

/** 폴링 응답 하나를 상태 패널 값으로 바꾼다. */
export function statusFromResponse(data, failureMessage) {
  const status = {
    ...createEmptyStatus(),
    visible: true,
    text: statusText(data, failureMessage),
    level: data.level || (data.status === "FAILURE" ? "error" : "info"),
    badge: badgeFor(data.status),
    progress: progressFor(data)
  };
  if (data.status === "SUCCESS") {
    const draft = !!data.result?.draft;
    Object.assign(status, {
      level: "success",
      text: draft ? "편집 화면에서 내용을 확인한 뒤 저장하세요" : "작업 완료",
      wikiUrl: data.result?.url || "",
      wikiLabel: draft ? "위키 편집 화면 열기" : "문서 보러가기",
      sourceUrl: data.result?.source_url || ""
    });
  } else if (data.status === "FAILURE") {
    status.failure = failureMessage;
  }
  return status;
}
