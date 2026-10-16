<script>
  import { onMount } from "svelte";
  import WikiHeader from "./components/WikiHeader.svelte";
  import SideNav from "./components/SideNav.svelte";
  import PendingApprovalScreen from "./components/PendingApprovalScreen.svelte";
  import SessionExpiredScreen from "./components/SessionExpiredScreen.svelte";
  import LoginPage from "./pages/LoginPage.svelte";
  import McpDraftsPage from "./pages/McpDraftsPage.svelte";
  import AdminDashboardPage from "./pages/AdminDashboardPage.svelte";
  import { base } from "./lib/api.js";
  import { navigate, queryParam, router, startRouter } from "./lib/router.svelte.js";
  import { ROUTE_HOME, ROUTE_LOGIN, ROUTE_ADMIN_DASHBOARD, safeReturnPath, navItemsFor, pageHeadingFor, documentTitleFor, isAdminOnlyRoute } from "./lib/routes.js";
  import { checkSession, logout, session } from "./lib/session.svelte.js";

  async function onLogout() { await logout(); navigate(ROUTE_LOGIN, { replace: true }); }
  function onLoggedIn(user) {
    if (user.is_approved) navigate(safeReturnPath(queryParam("next"), base), { replace: true });
  }
  onMount(() => {
    const stop = startRouter();
    let disposed = false;
    checkSession({ bootstrap: router.route !== ROUTE_LOGIN }).then((user) => {
      if (disposed) return;
      if (user?.is_approved && router.route === ROUTE_LOGIN) onLoggedIn(user);
      else if (!user && !session.error && router.route !== ROUTE_LOGIN) {
        const next = window.location.pathname + window.location.search;
        navigate(ROUTE_LOGIN + "?next=" + encodeURIComponent(next), { replace: true });
      } else if (router.route === ROUTE_HOME && user?.is_approved) navigate("/mcp-drafts", { replace: true });
    });
    return () => { disposed = true; stop(); };
  });
  $effect(() => {
    if (session.user && !session.user.is_admin && isAdminOnlyRoute(router.route)) navigate("/mcp-drafts", { replace: true });
  });
</script>

<svelte:head><title>{documentTitleFor(router.route)}</title></svelte:head>
<div class="app-frame">
  <WikiHeader />
  {#if !session.checked}<p role="status">계정 확인 중...</p>
  {:else if session.expired}<SessionExpiredScreen onAction={onLogout} />
  {:else if session.user && !session.user.is_approved}<PendingApprovalScreen username={session.user.username} {onLogout} />
  {:else if router.route === ROUTE_LOGIN}<LoginPage {onLoggedIn} />
  {:else if session.error}<p class="notice error" role="alert">{session.error}</p>
  {:else if session.user}
    <div class="app-shell">
      <SideNav navItems={navItemsFor(session.user.is_admin)} route={router.route} pageHeading={pageHeadingFor(router.route)} />
      <main class="workspace">
        {#key session.user.username}
          {#if router.route === ROUTE_ADMIN_DASHBOARD && session.user.is_admin}<AdminDashboardPage />
          {:else}<McpDraftsPage />{/if}
        {/key}
      </main>
    </div>
  {/if}
</div>
