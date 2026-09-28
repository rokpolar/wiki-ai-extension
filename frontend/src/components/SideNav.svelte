<script>
  /**
   * 좌측 레일 — 임시저장·보관함, 작업 상태, 도구 메뉴.
   * 로고·검색·사용자 메뉴·로그아웃은 위쪽 위키 헤더가 맡는다.
   * 활성 메뉴 뒤의 인디케이터는 활성 링크의 실제 위치·크기를 재서 옮긴다.
   */
  import { tick } from "svelte";

  import Link from "./Link.svelte";
  import StatusPanel from "./StatusPanel.svelte";

  let {
    navItems,
    route,
    pageHeading,
    showActions = true,
    draftCount = 0,
    draftSaving = false,
    blinkDraftSave = 0,
    onOpenDrafts,
    onSaveDraft
  } = $props();

  let navEl = $state();
  let indicatorStyle = $state("");
  let indicatorReady = $state(false);
  let blinking = $state(false);

  async function updateIndicator() {
    await tick();
    const index = navItems.findIndex((item) => item.path === route);
    const link = navEl?.querySelectorAll("a")[index];
    if (!link) {
      indicatorReady = false;
      return;
    }
    const navRect = navEl.getBoundingClientRect();
    const rect = link.getBoundingClientRect();
    indicatorStyle =
      `width: ${rect.width}px; height: ${rect.height}px; ` +
      `transform: translate3d(${rect.left - navRect.left}px, ${rect.top - navRect.top}px, 0);`;
    indicatorReady = true;
  }

  $effect(() => {
    route;
    navItems;
    updateIndicator();
  });

  $effect(() => {
    if (!navEl) return;
    const observer = new ResizeObserver(() => updateIndicator());
    observer.observe(navEl);
    return () => observer.disconnect();
  });

  // 작업 실패 등으로 blinkDraftSave가 늘면 임시저장 버튼을 한 번 깜빡인다
  $effect(() => {
    if (!blinkDraftSave || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    blinking = false;
    requestAnimationFrame(() => (blinking = true));
  });
</script>

<aside class="wiki-rail" aria-label="도구 내비게이션">
  {#if showActions}
    <div class="user-card">
      <div class="user-card-actions">
        <button type="button" class="draft-list-btn" onclick={onOpenDrafts}>
          보관함{draftCount ? ` (${draftCount})` : ""}
        </button>
        <button
          type="button"
          class="draft-save-btn"
          class:draft-save-btn-blink={blinking}
          onanimationend={() => (blinking = false)}
          onclick={onSaveDraft}
          disabled={draftSaving}
        >
          {draftSaving ? "저장 중" : "임시저장"}
        </button>
      </div>
    </div>

    <StatusPanel />
  {/if}

  <p class="rail-menu-heading">도구</p>
  <nav class="side-nav" bind:this={navEl}>
    <div
      class="side-nav-indicator"
      class:side-nav-indicator-ready={indicatorReady}
      style={indicatorStyle}
      aria-hidden="true"
    ></div>
    {#each navItems as item (item.path)}
      <Link
        to={item.path}
        class={route === item.path ? "active" : ""}
        aria-current={route === item.path ? "page" : undefined}
      >
        {item.label}
      </Link>
    {/each}
  </nav>

  <!-- 모바일에서는 레일 맨 위에 현재 화면 제목을 보여 준다 -->
  <div class="rail-top">
    <p class="rail-page-title">{pageHeading}</p>
  </div>
</aside>
