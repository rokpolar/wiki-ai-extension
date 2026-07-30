/** 화면에 값을 표시할 때 쓰는 형식 변환. */

// 임시저장 목록에 쓰는 짧은 날짜·시각 (예: 3월 4일 14:20)
export function formatDraftTime(ts) {
  if (!ts) return "";
  return new Date(ts * 1000).toLocaleString("ko-KR", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit"
  });
}

// 대기열 목록에 쓰는 전체 날짜·시각
export function formatQueueTime(ts) {
  if (!ts) return "-";
  return new Date(ts * 1000).toLocaleString("ko-KR");
}

// 대기열 작업의 입력 내용을 한 줄 요약으로 만듭니다
export function queueJobSummary(job) {
  const payload = job.payload || {};
  const parts = [];
  if (payload.page_title) parts.push(`제목: ${payload.page_title}`);
  if (payload.template_name) parts.push(`틀: ${payload.template_name}`);
  if (payload.url) parts.push(`URL: ${payload.url}`);
  if (payload.source_url) parts.push(`URL: ${payload.source_url}`);
  if (job.text_length) parts.push(`텍스트 ${job.text_length}자`);
  if (job.image_count) parts.push(`이미지 ${job.image_count}장`);
  return parts.join(" · ") || "입력 요약 없음";
}
