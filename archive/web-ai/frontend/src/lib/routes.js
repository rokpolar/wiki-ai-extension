/**
 * 클라이언트 라우팅 정의 — 경로 목록, 내비게이션 항목, 화면 제목.
 *
 * 화면 경로를 바꾸면 백엔드 app/api/spa.py의 SPA_ROUTES도 같이 바꿔야 한다.
 */

export const ROUTE_HOME = "/";
export const ROUTE_APPEND = "/append";
export const ROUTE_MCP_DRAFTS = "/mcp-drafts";
export const ROUTE_DCIMPORT = "/dcimport";
export const ROUTE_LOGIN = "/login";
export const ROUTE_ADMIN_QUEUE = "/admin/queue";
export const ROUTE_ADMIN_DASHBOARD = "/admin/dashboard";

export const ALL_ROUTES = [
  ROUTE_HOME,
  ROUTE_LOGIN,
  ROUTE_APPEND,
  ROUTE_MCP_DRAFTS,
  ROUTE_DCIMPORT,
  ROUTE_ADMIN_QUEUE,
  ROUTE_ADMIN_DASHBOARD
];

const USER_NAV = [
  { path: ROUTE_HOME, label: "새 문서 생성", shortLabel: "새 문서", icon: "document" },
  { path: ROUTE_APPEND, label: "기존 문서 수정", shortLabel: "문서 수정", icon: "edit" },
  { path: ROUTE_MCP_DRAFTS, label: "MCP 문서 초안", shortLabel: "MCP 초안", icon: "document" }
];

const ADMIN_NAV = [
  USER_NAV[0],
  { path: ROUTE_DCIMPORT, label: "디시에서 불러오기", shortLabel: "DC 불러오기", icon: "download" },
  USER_NAV[1],
  USER_NAV[2],
  { path: ROUTE_ADMIN_DASHBOARD, label: "대시보드", shortLabel: "대시보드", icon: "chart" },
  { path: ROUTE_ADMIN_QUEUE, label: "실패 대기열", shortLabel: "대기열", icon: "chart" }
];

// 좌우 스와이프·화면 전환 방향 계산용 순서 (좌→우로 갈수록 큰 값)
const ROUTE_ORDER = {
  [ROUTE_HOME]: 0,
  [ROUTE_DCIMPORT]: 1,
  [ROUTE_APPEND]: 2,
  [ROUTE_MCP_DRAFTS]: 3,
  [ROUTE_ADMIN_QUEUE]: 3,
  [ROUTE_ADMIN_DASHBOARD]: 4
};

const DOCUMENT_TITLES = {
  [ROUTE_LOGIN]: "AI Extension - 로그인",
  [ROUTE_DCIMPORT]: "AI Extension - 디시 import",
  [ROUTE_APPEND]: "AI Extension - 문서 수정",
  [ROUTE_MCP_DRAFTS]: "AI Extension - MCP 문서 초안",
  [ROUTE_ADMIN_QUEUE]: "AI Extension - 실패 대기열",
  [ROUTE_ADMIN_DASHBOARD]: "AI Extension - 운영자 대시보드"
};

const PAGE_HEADINGS = {
  [ROUTE_DCIMPORT]: "디시인사이드 import",
  [ROUTE_APPEND]: "기존 문서 수정",
  [ROUTE_MCP_DRAFTS]: "MCP 문서 초안",
  [ROUTE_ADMIN_QUEUE]: "실패 대기열",
  [ROUTE_ADMIN_DASHBOARD]: "운영자 대시보드"
};

/** 경로 끝 슬래시를 없애고, 모르는 경로는 홈으로 본다. */
export function normalizeRoute(path) {
  const trimmed = (path || "").replace(/\/+$/, "") || ROUTE_HOME;
  return ALL_ROUTES.includes(trimmed) ? trimmed : ROUTE_HOME;
}

/** 브라우저 경로(베이스 포함)에서 앱 라우트를 계산한다. */
export function routeFromPathname(pathname, base = "") {
  const path = base && pathname.startsWith(base) ? pathname.slice(base.length) : pathname;
  return normalizeRoute(path);
}

/** Keep an authenticated draft link and its query, restricted to known app routes. */
export function safeReturnPath(next, base = "") {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.includes("\\")) return ROUTE_HOME;
  const parsed = new URL(next, "https://local.invalid");
  if (parsed.origin !== "https://local.invalid") return ROUTE_HOME;
  const path = base && parsed.pathname.startsWith(`${base}/`) ? parsed.pathname.slice(base.length) : parsed.pathname;
  if (!ALL_ROUTES.includes(path) || path === ROUTE_LOGIN) return ROUTE_HOME;
  return path + parsed.search;
}

export function navItemsFor(isAdmin) {
  return isAdmin ? ADMIN_NAV : USER_NAV;
}

/** 좌우 스와이프로 오갈 수 있는 메인 화면들. */
export function swipeableRoutesFor(isAdmin) {
  return isAdmin ? [ROUTE_HOME, ROUTE_DCIMPORT, ROUTE_APPEND] : [ROUTE_HOME, ROUTE_APPEND];
}

export function isAdminOnlyRoute(path) {
  return path === ROUTE_DCIMPORT || path.startsWith("/admin/");
}

/** 화면 전환 방향 (1: 오른쪽 화면으로, -1: 왼쪽 화면으로). */
export function slideDirection(fromRoute, toRoute) {
  return (ROUTE_ORDER[toRoute] ?? 0) >= (ROUTE_ORDER[fromRoute] ?? 0) ? 1 : -1;
}

export function documentTitleFor(route) {
  return DOCUMENT_TITLES[route] || "AI Extension - 문서 생성";
}

export function pageHeadingFor(route) {
  return PAGE_HEADINGS[route] || "새 위키 문서 생성";
}
