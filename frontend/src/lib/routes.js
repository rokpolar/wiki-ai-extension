/**
 * 클라이언트 라우팅 정의 — 경로 목록, 내비게이션 항목, 화면 제목.
 *
 * 화면 경로를 바꾸면 백엔드 app/api/spa.py의 SPA_ROUTES도 같이 바꿔야 한다.
 */

export const ROUTE_HOME = "/";
export const ROUTE_MCP_DRAFTS = "/mcp-drafts";
export const ROUTE_LOGIN = "/login";
export const ROUTE_ADMIN_DASHBOARD = "/admin/dashboard";

export const ALL_ROUTES = [ROUTE_HOME, ROUTE_LOGIN, ROUTE_MCP_DRAFTS, ROUTE_ADMIN_DASHBOARD];

const USER_NAV = [{ path: ROUTE_MCP_DRAFTS, label: "MCP 문서 초안", shortLabel: "MCP 초안", icon: "document" }];
const ADMIN_NAV = [...USER_NAV, { path: ROUTE_ADMIN_DASHBOARD, label: "가입 승인 로그", shortLabel: "승인 로그", icon: "chart" }];
const ROUTE_ORDER = { [ROUTE_HOME]: 0, [ROUTE_MCP_DRAFTS]: 0, [ROUTE_ADMIN_DASHBOARD]: 1 };
const DOCUMENT_TITLES = { [ROUTE_LOGIN]: "SFFWiki - 로그인", [ROUTE_ADMIN_DASHBOARD]: "SFFWiki - 가입 승인 로그" };
const PAGE_HEADINGS = { [ROUTE_ADMIN_DASHBOARD]: "가입 승인 로그" };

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
  return navItemsFor(isAdmin).map((item) => item.path);
}

export function isAdminOnlyRoute(path) {
  return path.startsWith("/admin/");
}

/** 화면 전환 방향 (1: 오른쪽 화면으로, -1: 왼쪽 화면으로). */
export function slideDirection(fromRoute, toRoute) {
  return (ROUTE_ORDER[toRoute] ?? 0) >= (ROUTE_ORDER[fromRoute] ?? 0) ? 1 : -1;
}

export function documentTitleFor(route) {
  return DOCUMENT_TITLES[route] || "SFFWiki - MCP 문서 초안";
}

export function pageHeadingFor(route) {
  return PAGE_HEADINGS[route] || "MCP 문서 초안";
}
