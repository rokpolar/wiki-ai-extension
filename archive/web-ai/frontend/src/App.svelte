<script>
  /**
   * AI Extension 셸 — 로그인 상태에 따라 화면을 고르고, 레이아웃·라우팅·스와이프를 담당한다.
   *
   * 상태는 lib/*.svelte.js 모듈에, 화면은 pages/*에 있다.
   * 운영자 전용 화면은 필요할 때만 불러온다 (일반 사용자는 받지 않는다).
   */
  import { onMount } from "svelte";

  import DraftPanel from "./components/DraftPanel.svelte";
  import MobileTabNav from "./components/MobileTabNav.svelte";
  import PendingApprovalScreen from "./components/PendingApprovalScreen.svelte";
  import SessionExpiredScreen from "./components/SessionExpiredScreen.svelte";
  import SideNav from "./components/SideNav.svelte";
  import WikiHeader from "./components/WikiHeader.svelte";
  import { base } from "./lib/api.js";
  import { loadCatalog } from "./lib/catalog.svelte.js";
  import { drafts, loadDraft, openDraftPanel, refreshDrafts, saveDraft } from "./lib/drafts.svelte.js";
  import { DRAFT_APPEND, DRAFT_GENERATE } from "./lib/forms.svelte.js";
  import { navigate, queryParam, router, startRouter } from "./lib/router.svelte.js";
  import {
    ROUTE_ADMIN_DASHBOARD,
    ROUTE_ADMIN_QUEUE,
    ROUTE_APPEND,
    ROUTE_DCIMPORT,
    ROUTE_HOME,
    ROUTE_LOGIN,
    ROUTE_MCP_DRAFTS,
    documentTitleFor,
    isAdminOnlyRoute,
    navItemsFor,
    pageHeadingFor,
    routeFromPathname,
    safeReturnPath,
    swipeableRoutesFor
  } from "./lib/routes.js";
  import { checkSession, logout, session } from "./lib/session.svelte.js";
  import { isSwipeTarget, swipeDirection } from "./lib/swipe.js";
  import { task } from "./lib/task.svelte.js";
  import { motionDuration, swipeIn, swipeOut } from "./lib/transitions.js";
  import AppendPage from "./pages/AppendPage.svelte";
  import GeneratePage from "./pages/GeneratePage.svelte";
  import LoginPage from "./pages/LoginPage.svelte";

  // 운영자 전용 화면 — 별도 청크로 나눠 필요할 때만 받는다
  const LAZY_PAGES = {
    [ROUTE_MCP_DRAFTS]: () => import("./pages/McpDraftsPage.svelte"),
    [ROUTE_DCIMPORT]: () => import("./pages/DcImportPage.svelte"),
    [ROUTE_ADMIN_QUEUE]: () => import("./pages/AdminQueuePage.svelte"),
    [ROUTE_ADMIN_DASHBOARD]: () => import("./pages/AdminDashboardPage.svelte")
  };
  // 폼 화면은 tool-layout 격자 안에 둔다
  const TOOL_LAYOUT_ROUTES = new Set([ROUTE_HOME, ROUTE_APPEND, ROUTE_DCIMPORT, ROUTE_ADMIN_QUEUE]);
  const pageCache = new Map();

  function loadPage(route) {
    if (!pageCache.has(route)) pageCache.set(route, LAZY_PAGES[route]().then((module) => module.default));
    return pageCache.get(route);
  }

  const user = $derived(session.user);
  const isAdmin = $derived(!!user?.is_admin);
  const navItems = $derived(navItemsFor(isAdmin));
  const draftType = $derived(router.route === ROUTE_APPEND ? DRAFT_APPEND : DRAFT_GENERATE);
  const inApp = $derived(
    router.route !== ROUTE_LOGIN && session.checked && !!user?.is_approved && !session.expired
  );

  // ── 로그인 흐름 ───────────────────────────────────────────────────────────

  function goToLogin() {
    const current = window.location.pathname + window.location.search;
    navigate(`${ROUTE_LOGIN}?next=${encodeURIComponent(current)}`, { replace: true });
  }

  /** 로그인 후 돌아갈 화면 — next 파라미터는 앱 경로로만 해석한다 (외부 URL로 가지 않음). */
  function routeAfterLogin() {
    const next = queryParam("next");
    if (!next) return ROUTE_HOME;
    return safeReturnPath(next, base);
  }

  function prefetchAdminPages() {
    const schedule = window.requestIdleCallback || ((fn) => setTimeout(fn, 1500));
    schedule(() => Object.keys(LAZY_PAGES).forEach((route) => loadPage(route).catch(() => {})));
  }

  function enterApp(currentUser) {
    loadCatalog();
    if (currentUser.is_admin) prefetchAdminPages();
  }

  function onLoggedIn(loggedIn) {
    if (!loggedIn.is_approved) return;
    navigate(routeAfterLogin(), { replace: true });
    enterApp(loggedIn);
  }

  async function boot() {
    if (router.route === ROUTE_LOGIN) {
      const current = await checkSession({ bootstrap: false });
      if (current?.is_approved) onLoggedIn(current);
      return;
    }
    const current = await checkSession();
    if (!current && !session.error) goToLogin();
    else if (current?.is_approved) enterApp(current);
  }

  async function onLogout() {
    await logout();
    navigate(ROUTE_LOGIN, { replace: true });
  }

  onMount(() => {
    const stopRouter = startRouter();
    boot();
    return stopRouter;
  });

  // 비운영자가 운영자 전용 주소로 들어오면 홈으로 돌린다
  $effect(() => {
    if (user && !isAdmin && isAdminOnlyRoute(router.route)) navigate(ROUTE_HOME, { replace: true });
  });

  // 보관함 버튼의 개수는 지금 화면 종류(생성/수정)의 임시저장 수다
  $effect(() => {
    if (inApp) refreshDrafts(draftType);
  });

  // ── 임시저장 ──────────────────────────────────────────────────────────────

  async function onLoadDraft(draftId) {
    const type = await loadDraft(draftId);
    if (type) navigate(type === DRAFT_APPEND ? ROUTE_APPEND : ROUTE_HOME);
  }

  // ── 좌우 스와이프로 메인 화면 이동 (모바일) ──────────────────────────────

  let swipeStart = null;

  function onTouchStart(event) {
    const touch = event.touches[0];
    const routes = swipeableRoutesFor(isAdmin);
    swipeStart =
      touch && isSwipeTarget(event.target) && routes.includes(router.route)
        ? { x: touch.clientX, y: touch.clientY }
        : null;
  }

  function onTouchEnd(event) {
    const touch = event.changedTouches[0];
    if (!touch || !swipeStart) return;
    const direction = swipeDirection(swipeStart.x, swipeStart.y, touch.clientX, touch.clientY);
    swipeStart = null;
    const routes = swipeableRoutesFor(isAdmin);
    const next = routes[routes.indexOf(router.route) + direction];
    if (direction && next) navigate(next, { direction });
  }
</script>

<svelte:head>
  <title>{documentTitleFor(router.route)}</title>
</svelte:head>

<div class="app-frame">
  <WikiHeader />

  {#if router.route === ROUTE_LOGIN}
    {#if session.checked && user && !user.is_approved}
      <PendingApprovalScreen username={user.username} {onLogout} />
    {:else}
      <LoginPage {onLoggedIn} />
    {/if}
  {:else}
    <div class="app-shell">
      <SideNav
        {navItems}
        route={router.route}
        pageHeading={pageHeadingFor(router.route)}
        showActions={inApp}
        draftCount={drafts.type === draftType ? drafts.items.length : 0}
        draftSaving={drafts.saving}
        blinkDraftSave={task.blinkDraftSave}
        onOpenDrafts={() => openDraftPanel(draftType)}
        onSaveDraft={() => saveDraft(draftType)}
      />

      <main class="workspace">
        {#if !session.checked}
          <div class="route-view workspace-loading">
            <p class="lede" role="status">불러오는 중...</p>
          </div>
        {:else if user && !user.is_approved}
          <PendingApprovalScreen username={user.username} {onLogout} />
        {:else if !user && session.error}
          <SessionExpiredScreen
            message={`서버에 연결하지 못했습니다. ${session.error}`}
            actionLabel="다시 시도"
            onAction={boot}
          />
        {:else if !user || session.expired}
          <SessionExpiredScreen onAction={goToLogin} />
        {:else}
          <div
            class="workspace-stage"
            role="region"
            aria-label="문서 작업 화면"
            ontouchstart={onTouchStart}
            ontouchend={onTouchEnd}
            ontouchcancel={() => (swipeStart = null)}
          >
            {#key router.route}
              <div
                class="route-view"
                in:swipeIn={{ direction: router.direction, duration: motionDuration }}
                out:swipeOut={{ direction: router.direction, duration: motionDuration }}
              >
                <header class="page-header">
                  <div>
                    <h1>{pageHeadingFor(router.route)}</h1>
                  </div>
                </header>

                {#snippet page()}
                  {#if router.route === ROUTE_APPEND}
                    <AppendPage />
                  {:else if router.route in LAZY_PAGES}
                    {#await loadPage(router.route)}
                      <p class="lede" role="status">화면을 불러오는 중...</p>
                    {:then Page}
                      <Page />
                    {:catch}
                      <div class="notice error" role="alert">
                        화면을 불러오지 못했습니다. 새로고침해 주세요.
                      </div>
                    {/await}
                  {:else}
                    <GeneratePage />
                  {/if}
                {/snippet}

                {#if TOOL_LAYOUT_ROUTES.has(router.route)}
                  <section class="tool-layout">{@render page()}</section>
                {:else}
                  {@render page()}
                {/if}
              </div>
            {/key}
          </div>
        {/if}
      </main>

      {#if inApp}
        <MobileTabNav {navItems} route={router.route} />
      {/if}

      {#if drafts.open}
        <DraftPanel
          kindLabel={draftType === DRAFT_APPEND ? "기존 문서 수정" : "새 문서 생성"}
          onLoad={onLoadDraft}
        />
      {/if}
    </div>
  {/if}
</div>
