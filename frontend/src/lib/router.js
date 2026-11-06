/** 클라이언트 라우터 상태 — History API로 화면을 바꾸고 전환 방향을 기억한다. */

import { appUrl, base } from "./api.js";
import { normalizeRoute, routeFromPathname, slideDirection } from "./routes.js";
import { createStore } from "./store.js";

export const routerStore = createStore({
  route: routeFromPathname(window.location.pathname, base),
  direction: 1
});
export const router = routerStore.state;

let navigationGuard = null;
let navigationPending = false;
let historyIndex = Number(history.state?.sffIndex || 0);

export function registerNavigationGuard(guard) {
  navigationGuard = guard;
  return () => { if (navigationGuard === guard) navigationGuard = null; };
}

export async function confirmNavigation() {
  if (navigationPending) return false;
  navigationPending = true;
  try { return navigationGuard ? await navigationGuard() : true; }
  finally { navigationPending = false; }
}

export async function navigate(path, { replace = false, direction, skipGuard = false } = {}) {
  if (!skipGuard && !await confirmNavigation()) return false;
  const [pathname, search] = path.split("?");
  const next = normalizeRoute(pathname);
  const url = appUrl(next) + (search ? `?${search}` : "");
  if (!replace) historyIndex++;
  history[replace ? "replaceState" : "pushState"]({ sffIndex: historyIndex, route: next }, "", url);
  router.direction = direction ?? slideDirection(router.route, next);
  router.route = next;
  window.scrollTo({ top: 0 });
  return true;
}

export function startRouter() {
  history.replaceState({ ...history.state, sffIndex: historyIndex }, "");
  let restoring = false;
  let approvedPop = false;
  let requested = null;
  const apply = () => {
    const next = routeFromPathname(window.location.pathname, base);
    router.direction = slideDirection(router.route, next);
    router.route = next;
  };
  const onPopState = async (event) => {
    const targetIndex = event.state?.sffIndex;
    if (restoring) {
      restoring = false;
      const move = requested;
      requested = null;
      if (await confirmNavigation()) { approvedPop = true; history.go(move); }
      return;
    }
    if (approvedPop) { approvedPop = false; historyIndex = targetIndex; apply(); return; }
    if (typeof targetIndex !== "number" || targetIndex === historyIndex) { apply(); return; }
    requested = targetIndex - historyIndex;
    restoring = true;
    history.go(-requested);
  };
  window.addEventListener("popstate", onPopState);
  return () => { window.removeEventListener("popstate", onPopState); navigationGuard = null; };
}

/** 현재 URL의 쿼리 파라미터 하나를 읽는다. */
export function queryParam(name) {
  return new URLSearchParams(window.location.search).get(name);
}
