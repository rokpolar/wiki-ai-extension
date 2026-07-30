/** 위키 틀 이름 정규화·차단 목록·설명 문구. */

// AI Extension에서 사용할 수 없는 틀 (서버에서도 같이 막는다)
const BLOCKED_TEMPLATE_NAMES = new Set(["후기"]);

// 직접 입력 옵션을 나타내는 select 값
export const CUSTOM_TEMPLATE_VALUE = "__custom__";

// '틀:'·'Template:' 접두사를 떼어 냅니다
export function normalizeTemplateName(name) {
  return (name || "").trim().replace(/^(틀:|Template:)/i, "");
}

export function isBlockedTemplateName(name) {
  return BLOCKED_TEMPLATE_NAMES.has(normalizeTemplateName(name));
}

export function blockedTemplateMessage(name) {
  return `'${normalizeTemplateName(name)}' 틀은 AI Extension에서 사용할 수 없습니다.`;
}

// 선택된 틀의 설명·필드·출처를 한 줄 요약으로 만듭니다
export function templateHint(templates, name) {
  const template = templates.find((item) => item.name === name);
  if (!template) return "";

  const parts = [];
  if (template.description) parts.push(template.description);
  if (template.required?.length) parts.push(`필수: ${template.required.join(", ")}`);
  if (template.optional?.length) parts.push(`선택: ${template.optional.join(", ")}`);
  parts.push(`출처: ${templateSourceLabel(template)}`);
  return parts.join(" · ");
}

function templateSourceLabel(template) {
  const origin = template.source === "wiki" ? "미디어위키" : "로컬 스키마";
  if (template.has_template_data) return `${origin} + TemplateData`;
  if (template.source === "wiki") return `${origin} (TemplateData 없음)`;
  return origin;
}

// select에서 고른 값을 실제 틀 이름으로 바꿉니다 (직접 입력이면 입력값)
export function resolveSelectedTemplate(selected, customName) {
  if (selected === CUSTOM_TEMPLATE_VALUE) return customName.trim();
  return selected;
}

// 출처별로 틀 목록을 나눕니다 (select optgroup용)
export function templatesBySource(templates, source) {
  return templates.filter((item) => item.source === source);
}
