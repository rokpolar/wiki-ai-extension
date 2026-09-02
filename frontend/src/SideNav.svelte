<script>
  /**
   * 좌측 레일 — 로고, 사용자 카드(보관함·임시저장), 메뉴.
   *
   * 활성 메뉴 뒤의 주황색 인디케이터는 활성 링크의 실제 위치·크기를 재서 옮긴다.
   */
  import { tick } from "svelte";

  import StatusPanel from "./StatusPanel.svelte";
  import ThemeToggleButton from "./ThemeToggleButton.svelte";

  export let logoUrl;
  export let homeUrl;
  export let wikiHome;
  export let theme;
  export let navItems = [];
  export let route;
  export let hrefFor;
  export let authUser = null;
  export let draftCount = 0;
  export let draftSaving = false;
  export let draftSaveBlink = false;
  export let onNavigate;
  export let onOpenDraftPanel;
  export let onSaveDraft;
  export let onLogout;
  export let onDraftSaveBlinkEnd;
  export let onThemeToggle;
  export let pageHeading = "";
  export let status = null;

  let navEl;
  let indicatorReady = false;
  let indicatorStyle = "opacity: 0;";

  $: activeIndex = navItems.findIndex((item) => item.path === route);
  $: if (route && navEl) updateIndicator();

  // 활성 링크 위에 인디케이터를 겹쳐 놓습니다
  async function updateIndicator() {
    await tick();
    if (!navEl || activeIndex < 0) {
      indicatorReady = false;
      return;
    }

    const activeLink = navEl.querySelectorAll("a")[activeIndex];
    if (!activeLink) return;

    const navRect = navEl.getBoundingClientRect();
    const linkRect = activeLink.getBoundingClientRect();
    const x = linkRect.left - navRect.left;
    const y = linkRect.top - navRect.top;
    indicatorStyle =
      `width: ${linkRect.width}px; height: ${linkRect.height}px; ` +
      `transform: translate3d(${x}px, ${y}px, 0);`;
    indicatorReady = true;
  }

  // 레일 크기가 바뀌면 인디케이터 위치를 다시 잡습니다
  function trackResize(node) {
    navEl = node;
    const onResize = () => updateIndicator();
    const resizeObserver =
      typeof ResizeObserver !== "undefined" ? new ResizeObserver(onResize) : null;
    resizeObserver?.observe(node);
    window.addEventListener("resize", onResize);
    updateIndicator();

    return {
      destroy() {
        resizeObserver?.disconnect();
        window.removeEventListener("resize", onResize);
        if (navEl === node) navEl = null;
      }
    };
  }
</script>

<aside class="wiki-rail" aria-label="도구 내비게이션">
  <div class="rail-top">
    <a class="site-wordmark" href={homeUrl}>
      <img class="site-logo-icon" src={logoUrl} alt="" width="40" height="40" />
      <span class="site-wordmark-title">sffwiki AI Extension</span>
    </a>
    <div class="rail-header-actions">
      <h1 class="rail-page-title">{pageHeading}</h1>
      <div class="rail-header-buttons">
        <ThemeToggleButton {theme} on:click={onThemeToggle} />
        <a class="wiki-back-btn" href={wikiHome}>sffwiki로 돌아가기</a>
      </div>
    </div>
  </div>

  {#if authUser}
    <div class="user-card">
      <div class="user-card-head">
        <p class="user-card-name" title={authUser.username}>{authUser.username}</p>
        <button type="button" class="user-logout-btn" on:click={onLogout}>로그아웃</button>
      </div>
      <div class="user-card-actions">
        <button type="button" class="draft-list-btn" on:click={onOpenDraftPanel}>
          보관함{draftCount ? ` (${draftCount})` : ""}
        </button>
        <button
          type="button"
          class="draft-save-btn"
          class:draft-save-btn-blink={draftSaveBlink}
          on:animationend={onDraftSaveBlinkEnd}
          on:click={onSaveDraft}
          disabled={draftSaving}
        >
          {draftSaving ? "저장 중" : "임시저장"}
        </button>
      </div>
    </div>
    <StatusPanel {status} />
  {/if}

  <nav class="side-nav" use:trackResize>
    <div
      class="side-nav-indicator"
      class:side-nav-indicator-ready={indicatorReady}
      style={indicatorStyle}
      aria-hidden="true"
    ></div>
    {#each navItems as item}
      <a
        class:active={route === item.path}
        href={hrefFor(item.path)}
        on:click={(event) => onNavigate(item.path, event)}
      >
        {item.label}
      </a>
    {/each}
  </nav>
</aside>
