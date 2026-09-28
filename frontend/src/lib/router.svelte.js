/** 클라이언트 라우터 상태 — History API로 화면을 바꾸고 전환 방향을 기억한다. */

import { appUrl, base } from "./api.js";
import { normalizeRoute, routeFromPathname, slideDirection } from "./routes.js";

export const router = $state({
  route: routeFromPathname(window.location.pathname, base),
  direction: 1
});

/**
 * 화면을 바꾼다. path에 쿼리를 붙일 수 있다 (예: "/login?next=%2Fappend").
 * @param {string} path
 * @param {{replace?: boolean, direction?: number}} [options]
 */
export function navigate(path, { replace = false, direction } = {}) {
  const [pathname, search] = path.split("?");
  const next = normalizeRoute(pathname);
  const url = appUrl(next) + (search ? `?${search}` : "");
  history[replace ? "replaceState" : "pushState"]({ route: next }, "", url);
  router.direction = direction ?? slideDirection(router.route, next);
  router.route = next;
  window.scrollTo({ top: 0 });
}

/** 뒤로/앞으로 가기를 반영한다. 정리 함수를 반환한다. */
export function startRouter() {
  const onPopState = () => {
    const next = routeFromPathname(window.location.pathname, base);
    router.direction = slideDirection(router.route, next);
    router.route = next;
  };
  window.addEventListener("popstate", onPopState);
  return () => window.removeEventListener("popstate", onPopState);
}

/** 현재 URL의 쿼리 파라미터 하나를 읽는다. */
export function queryParam(name) {
  return new URLSearchParams(window.location.search).get(name);
}
