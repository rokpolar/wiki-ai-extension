/** 위키 틀 이름 정규화·차단 목록·설명 문구. */

// AI Extension에서 사용할 수 없는 틀 (서버 app/services/templates.py와 같게 유지)
const BLOCKED_TEMPLATE_NAMES = new Set(["후기"]);

// 직접 입력 옵션을 나타내는 select 값
export const CUSTOM_TEMPLATE_VALUE = "__custom__";

/** '틀:'·'Template:' 접두사를 뗀다. */
export function normalizeTemplateName(name) {
  return (name || "").trim().replace(/^(틀:|Template:)/i, "");
}

export function isBlockedTemplateName(name) {
  return BLOCKED_TEMPLATE_NAMES.has(normalizeTemplateName(name).toLowerCase());
}

export function blockedTemplateMessage(name) {
  return `'${normalizeTemplateName(name)}' 틀은 AI Extension에서 사용할 수 없습니다.`;
}

/** 선택된 틀의 설명·필수/선택 필드를 한 줄로 요약한다. */
export function templateHint(templates, name) {
  const template = templates.find((item) => item.name === name);
  if (!template) return "";
  const parts = [];
  if (template.description) parts.push(template.description);
  if (template.required?.length) parts.push(`필수: ${template.required.join(", ")}`);
  if (template.optional?.length) parts.push(`선택: ${template.optional.join(", ")}`);
  if (!template.has_template_data) parts.push("TemplateData 없음");
  return parts.join(" · ");
}

/** select에서 고른 값을 실제 틀 이름으로 바꾼다 (직접 입력이면 입력값). */
export function resolveSelectedTemplate(selected, customName) {
  return selected === CUSTOM_TEMPLATE_VALUE ? (customName || "").trim() : selected;
}

/**
 * 저장된 틀 이름을 select/직접입력 상태로 되돌린다.
 * @returns {{templateName: string, templateCustom: string}}
 */
export function templateSelection(templates, savedName, savedCustom = "") {
  if (!savedName || isBlockedTemplateName(savedName)) return { templateName: "", templateCustom: "" };
  if (templates.some((item) => item.name === savedName)) {
    return { templateName: savedName, templateCustom: "" };
  }
  const custom = savedCustom || savedName;
  if (isBlockedTemplateName(custom)) return { templateName: "", templateCustom: "" };
  return { templateName: CUSTOM_TEMPLATE_VALUE, templateCustom: custom };
}
