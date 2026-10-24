/** filter-extension 백엔드 API 호출 헬퍼. */
const BASE = (window.FILTER_BASE || "").replace(/\/$/, "");

async function getJSON(path, { signal } = {}) {
  const res = await fetch(`${BASE}${path}`, { signal, headers: { Accept: "application/json" } });
  if (!res.ok) {
    let detail = "";
    try {
      const body = await res.json();
      detail = body.error || JSON.stringify(body);
    } catch (_) {}
    throw new Error(detail || `요청 실패 (${res.status})`);
  }
  return res.json();
}

export function fetchTemplates() {
  return getJSON("/api/templates");
}

export function fetchGroup(template, options) {
  return getJSON(`/api/group/${encodeURIComponent(template)}`, options);
}

export async function refreshGroup(template) {
  const res = await fetch(`${BASE}/api/group/${encodeURIComponent(template)}/refresh`, {
    method: "POST",
    headers: { Accept: "application/json" }
  });
  if (!res.ok) throw new Error(`새로고침 실패 (${res.status})`);
  return res.json();
}
