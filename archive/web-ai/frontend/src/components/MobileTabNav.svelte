<script>
  // 모바일 하단 탭 — 아이콘 + 짧은 라벨
  import Link from "./Link.svelte";

  let { navItems, route } = $props();
</script>

<nav class="mobile-tab-nav" aria-label="도구 내비게이션">
  {#each navItems as item (item.path)}
    <Link to={item.path} class={route === item.path ? "active" : ""} aria-current={route === item.path ? "page" : undefined}>
      <span class="mobile-nav-icon" aria-hidden="true">
        {#if item.icon === "document"}
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><polyline points="14 2 14 8 20 8" /><line x1="12" y1="18" x2="12" y2="12" /><line x1="9" y1="15" x2="15" y2="15" /></svg>
        {:else if item.icon === "download"}
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" /><polyline points="7 10 12 15 17 10" /><line x1="12" y1="15" x2="12" y2="3" /></svg>
        {:else if item.icon === "edit"}
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7" /><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z" /></svg>
        {:else}
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12" /></svg>
        {/if}
      </span>
      <span class="mobile-nav-label">{item.shortLabel || item.label}</span>
    </Link>
  {/each}
</nav>
