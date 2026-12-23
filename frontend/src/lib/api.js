/**
 * 백엔드 API 클라이언트.
 *
 * - 앱은 위키 아래 하위 경로(/ai-extension 등)에 마운트되므로 모든 URL에 베이스 경로를 붙인다.
 * - API는 모두 /api 아래에 있고, 오류 응답은 항상 {error, code} 모양이다.
 * - 로그인 세션이 끊기면(401) 등록된 핸들러에 알린다 (세션 만료 화면 전환용).
 */

// index.html의 인라인 스크립트가 모듈 로드 전에 채워 준다
export const base = (globalThis.AI_EXTENSION_BASE || "").replace(/\/$/, "");

/** 앱 내부 경로에 베이스 경로를 붙인다. */
export function appUrl(path = "/") {
  return `${base}${path.startsWith("/") ? path : `/${path}`}`;
}

/** 값이 있는 항목만 쿼리 문자열로 만든다. */
export function queryString(params = {}) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== "" && value !== null && value !== undefined) query.set(key, String(value));
  }
  const text = query.toString();
  return text ? `?${text}` : "";
}

export class ApiError extends Error {
  constructor(status, code, message) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

let unauthorizedHandler = null;

/** 로그인 세션이 끊겼을 때(401) 호출할 함수를 등록한다. */
export function onUnauthorized(handler) {
  unauthorizedHandler = handler;
}

async function readBody(response) {
  const type = response.headers.get("content-type") || "";
  if (type.includes("application/json")) return response.json().catch(() => null);
  return null;
}

/**
 * @param {string} method
 * @param {string} path /api 뒤의 경로 (예: "/templates")
 * @param {{json?: unknown, form?: FormData, query?: object, signal?: AbortSignal, allow401?: boolean, raw?: boolean}} [options]
 */
async function request(method, path, { json, form, query, signal, allow401 = false, raw = false, headers = {} } = {}) {
  const init = { method, credentials: "same-origin", signal, headers: { ...headers } };
  if (json !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(json);
  } else if (form) {
    init.body = form;
  }

  let response;
  try {
    response = await fetch(appUrl(`/api${path}`) + queryString(query), init);
  } catch (error) {
    if (error?.name === "AbortError") throw error;
    throw new ApiError(0, "NETWORK_ERROR", "서버에 연결할 수 없습니다.");
  }

  if (response.ok && raw) return response;
  const data = await readBody(response);
  if (response.ok) return data;

  const error = new ApiError(
    response.status,
    data?.code || `HTTP_${response.status}`,
    data?.error || `요청에 실패했습니다 (HTTP ${response.status}).`
  );
  if (response.status === 401 && !allow401) unauthorizedHandler?.(error);
  throw error;
}

export const api = {
  get: (path, options) => request("GET", path, options),
  post: (path, options) => request("POST", path, options),
  delete: (path, options) => request("DELETE", path, options),
  /** 응답 본문을 Blob으로 받는다 (임시저장 이미지 등). */
  blob: async (path, options) => (await request("GET", path, { ...options, raw: true })).blob()
};

/** 사용자에게 보여줄 오류 문구. */
export function errorText(error, fallback = "요청에 실패했습니다.") {
  return error?.message || fallback;
}

/** 일시적인 오류(네트워크, 서버 5xx)인지 판단한다 — 폴링 재시도 여부에 쓴다. */
export function isTransient(error) {
  return error instanceof ApiError && (error.status === 0 || error.status >= 500);
}
