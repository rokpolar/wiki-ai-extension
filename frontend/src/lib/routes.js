/**
 * 클라이언트 라우팅 정의 — 경로 목록, 내비게이션 항목, 화면 제목.
 *
 * 화면 제목·헤딩을 여기 표로 모아 두면 마크업에서 긴 삼항 연쇄가 사라진다.
 */

import { base } from "./api.js";

export const ROUTE_HOME = "/";
export const ROUTE_APPEND = "/append";
export const ROUTE_DCIMPORT = "/dcimport";
export const ROUTE_LOGIN = "/login";
export const ROUTE_ADMIN_QUEUE = "/admin/queue";
export const ROUTE_ADMIN_DASHBOARD = "/admin/dashboard";
export const ROUTE_ADMIN_BOT_DRAFTS = "/admin/bot-drafts";

const USER_NAV_ITEMS = [
  { path: ROUTE_HOME, label: "새 문서 생성", shortLabel: "새 문서" },
  { path: ROUTE_APPEND, label: "기존 문서 수정", shortLabel: "문서 수정" }
];

const DC_IMPORT_NAV_ITEM = {
  path: ROUTE_DCIMPORT,
  label: "디시에서 불러오기",
  shortLabel: "DC 불러오기"
};

const ADMIN_NAV_ITEMS = [
  { path: ROUTE_ADMIN_DASHBOARD, label: "대시보드", shortLabel: "대시보드" },
  { path: ROUTE_ADMIN_BOT_DRAFTS, label: "봇 초안", shortLabel: "봇 초안" },
  { path: ROUTE_ADMIN_QUEUE, label: "실패 대기열", shortLabel: "대기열" }
];

export const USER_NAV = USER_NAV_ITEMS;

// 좌우 스와이프 이동 순서 (좌→우로 갈수록 큰 값)
const ROUTE_ORDER = {
  [ROUTE_HOME]: 0,
  [ROUTE_DCIMPORT]: 1,
  [ROUTE_APPEND]: 2,
  [ROUTE_ADMIN_QUEUE]: 3,
  [ROUTE_ADMIN_BOT_DRAFTS]: 4,
  [ROUTE_ADMIN_DASHBOARD]: 5
};

const DOCUMENT_TITLES = {
  [ROUTE_LOGIN]: "AI Extension - 로그인",
  [ROUTE_DCIMPORT]: "AI Extension - 디시 import",
  [ROUTE_APPEND]: "AI Extension - 문서 추가",
  [ROUTE_ADMIN_QUEUE]: "AI Extension - 실패 대기열",
  [ROUTE_ADMIN_DASHBOARD]: "AI Extension - 운영자 대시보드"
};
const DEFAULT_DOCUMENT_TITLE = "AI Extension - 문서 생성";

const PAGE_HEADINGS = {
  [ROUTE_DCIMPORT]: "디시인사이드 import",
  [ROUTE_APPEND]: "기존 문서 수정",
  [ROUTE_ADMIN_QUEUE]: "실패 대기열",
  [ROUTE_ADMIN_BOT_DRAFTS]: "봇 수집 초안",
  [ROUTE_ADMIN_DASHBOARD]: "운영자 대시보드"
};
const DEFAULT_PAGE_HEADING = "새 위키 문서 생성";

// 현재 URL에서 앱 라우트 경로를 계산합니다
export function currentRoute() {
  let path = window.location.pathname;
  if (base && path.startsWith(base)) {
    path = path.slice(base.length) || ROUTE_HOME;
  }
  if (path === "") return ROUTE_HOME;
  return path.replace(/\/$/, "") || ROUTE_HOME;
}

// 경로 끝의 슬래시를 없앤 표준 형태로 만듭니다
export function normalizeRoute(path) {
  return path.replace(/\/$/, "") || ROUTE_HOME;
}

// 운영자 여부에 따라 사이드 네비 항목을 구성합니다 (디시 import는 운영자 전용)
export function buildNavItems(isAdmin) {
  if (!isAdmin) return USER_NAV_ITEMS;
  return [USER_NAV_ITEMS[0], DC_IMPORT_NAV_ITEM, USER_NAV_ITEMS[1], ...ADMIN_NAV_ITEMS];
}

// 좌우 스와이프로 이동할 수 있는 메인 화면 목록입니다
export function swipeableRoutesFor(isAdmin) {
  return isAdmin
    ? [ROUTE_HOME, ROUTE_DCIMPORT, ROUTE_APPEND]
    : [ROUTE_HOME, ROUTE_APPEND];
}

// 운영자만 접근 가능한 라우트인지 확인합니다
export function isAdminOnlyRoute(path) {
  return path === ROUTE_DCIMPORT || path.startsWith("/admin/");
}

// 라우트 전환 방향(1: 오른쪽으로, -1: 왼쪽으로)을 계산합니다
export function resolveSlideDirection(fromRoute, toRoute) {
  const fromIndex = ROUTE_ORDER[fromRoute] ?? 0;
  const toIndex = ROUTE_ORDER[toRoute] ?? 0;
  return toIndex >= fromIndex ? 1 : -1;
}

// 브라우저 탭에 표시할 문서 제목입니다
export function documentTitleFor(route) {
  return DOCUMENT_TITLES[route] || DEFAULT_DOCUMENT_TITLE;
}

// 화면 상단에 표시할 헤딩 문구입니다
export function pageHeadingFor(route) {
  return PAGE_HEADINGS[route] || DEFAULT_PAGE_HEADING;
}
