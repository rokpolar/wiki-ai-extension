<script>
  // 모바일 하단 탭 — 아이콘 + 짧은 라벨
  import { ROUTE_APPEND, ROUTE_DCIMPORT, ROUTE_HOME } from "./lib/routes.js";

  export let navItems = [];
  export let route;
  export let hrefFor;
  export let onNavigate;

  const ICON_BY_ROUTE = {
    [ROUTE_HOME]: "document",
    [ROUTE_DCIMPORT]: "download",
    [ROUTE_APPEND]: "edit"
  };

  function iconFor(path) {
    return ICON_BY_ROUTE[path] || "chart";
  }
</script>

<nav class="mobile-tab-nav" aria-label="도구 내비게이션">
  {#each navItems as item}
    <a
      class:active={route === item.path}
      href={hrefFor(item.path)}
      on:click={(event) => onNavigate(item.path, event)}
    >
      <span class="mobile-nav-icon" aria-hidden="true">
        {#if iconFor(item.path) === "document"}
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="12" y1="18" x2="12" y2="12"/><line x1="9" y1="15" x2="15" y2="15"/></svg>
        {:else if iconFor(item.path) === "download"}
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>
        {:else if iconFor(item.path) === "edit"}
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/></svg>
        {:else}
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>
        {/if}
      </span>
      <span class="mobile-nav-label">{item.shortLabel || item.label}</span>
    </a>
  {/each}
</nav>
