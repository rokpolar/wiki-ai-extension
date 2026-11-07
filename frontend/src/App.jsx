import { useEffect } from "react";

import PendingApprovalScreen from "./components/PendingApprovalScreen.jsx";
import SessionExpiredScreen from "./components/SessionExpiredScreen.jsx";
import SideNav from "./components/SideNav.jsx";
import WikiHeader from "./components/WikiHeader.jsx";
import { base } from "./lib/api.js";
import { confirmNavigation, navigate, queryParam, router, routerStore, startRouter } from "./lib/router.js";
import {
  ROUTE_ADMIN_DASHBOARD,
  ROUTE_HOME,
  ROUTE_LOGIN,
  documentTitleFor,
  isAdminOnlyRoute,
  navItemsFor,
  pageHeadingFor,
  safeReturnPath
} from "./lib/routes.js";
import { checkSession, logout, session, sessionStore } from "./lib/session.js";
import { useStore } from "./lib/store.js";
import AdminDashboardPage from "./pages/AdminDashboardPage.jsx";
import LoginPage from "./pages/LoginPage.jsx";
import McpDraftsPage from "./pages/McpDraftsPage.jsx";

async function onLogout() {
  if (!(await confirmNavigation())) return;
  await logout();
  navigate(ROUTE_LOGIN, { replace: true, skipGuard: true });
}

function onLoggedIn(user) {
  if (user.is_approved) navigate(safeReturnPath(queryParam("next"), base), { replace: true });
}

function Workspace({ user, route }) {
  return (
    <div className="app-shell">
      <SideNav navItems={navItemsFor(user.is_admin)} route={route} pageHeading={pageHeadingFor(route)} />
      <main className="workspace">
        {session.expired ? <SessionExpiredScreen onAction={onLogout} /> : null}
        {user.account_mismatch ? (
          <p className="notice info" role="status">
            현재 문서 작업 계정은 {user.username}입니다. 위키 화면은 {user.wiki_username} 계정으로 로그인되어 있습니다.
            계정을 바꾸려면 문서 작업실에서 로그아웃한 뒤 다시 로그인하세요.
          </p>
        ) : null}
        {route === ROUTE_ADMIN_DASHBOARD && user.is_admin ? (
          <AdminDashboardPage key={user.username} />
        ) : (
          <McpDraftsPage key={user.username} />
        )}
      </main>
    </div>
  );
}

export default function App() {
  useStore(routerStore);
  useStore(sessionStore);
  const { route } = router;
  const { checked, error, expired, user } = session;

  useEffect(() => {
    document.title = documentTitleFor(route);
  }, [route]);

  useEffect(() => {
    const stop = startRouter();
    let disposed = false;
    checkSession({ bootstrap: router.route !== ROUTE_LOGIN }).then((current) => {
      if (disposed) return;
      if (current?.is_approved && router.route === ROUTE_LOGIN) onLoggedIn(current);
      else if (!current && !session.error && router.route !== ROUTE_LOGIN) {
        const next = window.location.pathname + window.location.search;
        navigate(`${ROUTE_LOGIN}?next=${encodeURIComponent(next)}`, { replace: true });
      } else if (router.route === ROUTE_HOME && current?.is_approved) navigate("/mcp-drafts", { replace: true });
    });
    return () => {
      disposed = true;
      stop();
    };
  }, []);

  useEffect(() => {
    if (user && !user.is_admin && isAdminOnlyRoute(route)) navigate("/mcp-drafts", { replace: true });
  }, [user, route]);

  let content = null;
  if (!checked) content = <p role="status">계정 확인 중...</p>;
  else if (expired && !user) content = <SessionExpiredScreen onAction={onLogout} />;
  else if (user && !user.is_approved) content = <PendingApprovalScreen username={user.username} onLogout={onLogout} />;
  else if (route === ROUTE_LOGIN) content = <LoginPage onLoggedIn={onLoggedIn} />;
  else if (error) {
    content = (
      <p className="notice error" role="alert">
        {error}
      </p>
    );
  } else if (user) content = <Workspace user={user} route={route} />;

  return (
    <div className="app-frame">
      <WikiHeader />
      {content}
    </div>
  );
}
