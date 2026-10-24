<script>
  import { onDestroy } from "svelte";
  import { createLatestRequest } from "./lib/latestRequest.js";
  import { fetchTemplates, fetchGroup } from "./api.js";
  import { toggleTheme } from "./theme.js";
  import { i18n, t, setLocale, SUPPORTED, LOCALE_NAMES, localeExplicit } from "./i18n.svelte.js";
  import { matchesFilters } from "./lib/filtering.js";
  import GroupSelector from "./lib/GroupSelector.svelte";
  import FacetSidebar from "./lib/FacetSidebar.svelte";
  import ProductCard from "./lib/ProductCard.svelte";
  import CompareBar from "./lib/CompareBar.svelte";
  import CompareView from "./lib/CompareView.svelte";
  import ThemeToggleButton from "./ThemeToggleButton.svelte";

  const groupRequest = createLatestRequest();
  onDestroy(() => groupRequest.cancel());

  const COMPARE_MAX = 4;

  const WIKI_HOME = "https://sffwiki.org/";

  let groups = $state([]);
  let current = $state("");
  let group = $state(null);
  let loadingGroups = $state(true);
  let loadingGroup = $state(false);
  let error = $state("");
  let theme = $state(document.documentElement.dataset.theme || "light");

  let search = $state("");
  let tagFilters = $state({});   // {field: [values]}
  let rangeFilters = $state({}); // {field: {min,max}}
  let currency = $state("");
  const visibleFacets = $derived((group?.facets || []).filter((facet) => !facet.currency || facet.currency === currency));
  let sortKey = $state("");      // "" = 이름순
  let showFilters = $state(false); // 필터 패널 토글(기본 닫힘 → 부품군만 먼저 선택)

  let compareSet = $state([]);     // 비교 담은 제품(item) 목록, 최대 COMPARE_MAX
  let showCompare = $state(false); // 비교 뷰 활성화 여부

  // 범위 패싯 메타(스펙바/정렬 단위·범위용)
  const ranges = $derived(
    Object.fromEntries(
      (group?.facets || [])
        .filter((f) => f.widget === "range" || f.widget === "dimensions")
        .map((f) => [f.field, { min: f.min, max: f.max, unit: f.unit }])
    )
  );

  const sortOptions = $derived(
    visibleFacets
      .filter((f) => (f.widget === "range" || f.widget === "dimensions") && !(group?.configuration_fields || []).includes(f.field))
      .map((f) => ({ key: f.field, label: f.label }))
  );

  const activeFilterCount = $derived(
    (search.trim() ? 1 : 0) +
      Object.values(tagFilters).filter((v) => v && v.length).length +
      Object.values(rangeFilters).filter((v) => v && (v.min != null || v.max != null)).length
  );

  const hasActiveFilters = $derived(activeFilterCount > 0);

  const hasFacets = $derived((group?.facets || []).length > 0);

  const filtered = $derived(applyFilters(group?.items || []));

  function applyFilters(items) {
    const q = search.trim().toLowerCase();
    let out = items.filter((item) => {
      if (q) {
        const hay = (item.title + " " + Object.values(item.display || {}).join(" ")).toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return matchesFilters(item, tagFilters, rangeFilters, group?.sku_fields || [], group?.configuration_fields || []);
    });

    if (sortKey) {
      out = [...out].sort((a, b) => {
        const av = a.num?.[sortKey];
        const bv = b.num?.[sortKey];
        if (av == null && bv == null) return 0;
        if (av == null) return 1;
        if (bv == null) return -1;
        return bv - av; // 큰 값 우선
      });
    } else {
      out = [...out].sort((a, b) => a.title.localeCompare(b.title, i18n.locale));
    }
    return out;
  }

  // --- 필터 조작 -----------------------------------------------------------
  function setCurrency(value) {
    currency = value;
    const moneyFields = new Set((group?.facets || []).filter((f) => f.currency).map((f) => f.field));
    rangeFilters = Object.fromEntries(Object.entries(rangeFilters).filter(([field]) => !moneyFields.has(field)));
    if (moneyFields.has(sortKey)) sortKey = "";
    syncUrl();
  }
  function toggleTag(field, value) {
    const cur = tagFilters[field] || [];
    const next = cur.includes(value) ? cur.filter((v) => v !== value) : [...cur, value];
    tagFilters = { ...tagFilters, [field]: next };
    syncUrl();
  }
  function setRange(field, value) {
    rangeFilters = { ...rangeFilters, [field]: value };
    syncUrl();
  }
  function setSearch(value) {
    search = value;
    syncUrl();
  }
  function resetFilters() {
    search = "";
    tagFilters = {};
    rangeFilters = {};
    syncUrl();
  }
  function toggleFilters() {
    showFilters = !showFilters;
  }
  function closeFilters() {
    showFilters = false;
  }

  // --- 비교 담기 ----------------------------------------------------------
  function toggleCompare(item) {
    const idx = compareSet.findIndex((c) => c.title === item.title);
    if (idx >= 0) {
      compareSet = compareSet.filter((c) => c.title !== item.title);
    } else if (compareSet.length < COMPARE_MAX) {
      compareSet = [...compareSet, item];
    }
  }
  function removeCompare(title) {
    compareSet = compareSet.filter((c) => c.title !== title);
    if (compareSet.length < 2) showCompare = false;
  }
  function clearCompare() {
    compareSet = [];
    showCompare = false;
  }
  function openCompare() {
    if (compareSet.length >= 2) showCompare = true;
  }
  function closeCompare() {
    showCompare = false;
  }

  // --- URL 동기화 ----------------------------------------------------------
  function syncUrl() {
    const params = new URLSearchParams();
    if (current) params.set("g", current);
    if (currency) params.set("c", currency);
    if (search.trim()) params.set("q", search.trim());
    const f = {};
    for (const [k, v] of Object.entries(tagFilters)) if (v && v.length) f["t:" + k] = v;
    for (const [k, v] of Object.entries(rangeFilters))
      if (v && (v.min != null || v.max != null)) f["r:" + k] = v;
    if (Object.keys(f).length) params.set("f", JSON.stringify(f));
    if (sortKey) params.set("s", sortKey);
    if (localeExplicit()) params.set("lang", i18n.locale);
    const qs = params.toString();
    history.replaceState(null, "", qs ? `?${qs}` : location.pathname);
  }

  function readUrl() {
    const p = new URLSearchParams(location.search);
    search = p.get("q") || "";
    sortKey = p.get("s") || "";
    currency = p.get("c") || "";
    try {
      const f = JSON.parse(p.get("f") || "{}");
      const t = {}, r = {};
      for (const [k, v] of Object.entries(f)) {
        if (k.startsWith("t:")) t[k.slice(2)] = v;
        else if (k.startsWith("r:")) r[k.slice(2)] = v;
      }
      tagFilters = t;
      rangeFilters = r;
    } catch (_) {}
    return p.get("g") || "";
  }

  // --- 데이터 로드 ---------------------------------------------------------
  async function selectGroup(name, { keepFilters = false } = {}) {
    if (!keepFilters) {
      search = "";
      tagFilters = {};
      rangeFilters = {};
      sortKey = "";
      currency = "";
    }
    compareSet = [];
    showCompare = false;
    current = name;
    group = null;
    error = "";
    loadingGroup = true;
    syncUrl();
    await groupRequest.run((signal) => fetchGroup(name, { signal }), {
      success: (data) => {
        if (data?.template !== name) {
          error = t("loadGroupError");
          return;
        }
        group = data;
        currency = (group.price_currencies || []).includes(currency) ? currency : group.default_currency || "";
        if (!sortKey && group?.card?.sort_default) sortKey = group.card.sort_default;
      },
      error: (cause) => { error = cause.message || t("loadGroupError"); },
      finish: () => { loadingGroup = false; }
    });
  }

  async function init() {
    try {
      const data = await fetchTemplates();
      groups = data.groups || [];
    } catch (e) {
      error = e.message || t("loadListError");
      loadingGroups = false;
      return;
    }
    loadingGroups = false;
    const urlGroup = readUrl();
    const start = groups.find((g) => g.name === urlGroup)?.name || groups[0]?.name;
    if (start) selectGroup(start, { keepFilters: !!urlGroup });
  }

  init();
</script>

<div class="app" class:has-compare-bar={compareSet.length > 0 && !showCompare}>
  <header class="topbar">
    <h1><a class="brand" href={WIKI_HOME}>sffwiki</a></h1>
    <div class="spacer"></div>
    <select
      class="lang-select"
      aria-label={t("language")}
      value={i18n.locale}
      onchange={(e) => {
        setLocale(e.currentTarget.value);
        syncUrl();
      }}
    >
      {#each SUPPORTED as l (l)}
        <option value={l}>{LOCALE_NAMES[l]}</option>
      {/each}
    </select>
    <ThemeToggleButton
      {theme}
      onclick={() => (theme = toggleTheme(theme))}
    />
  </header>

  {#if loadingGroups}
    <div class="spinner"></div>
  {:else if error && !groups.length}
    <p class="notice error">{error}</p>
  {:else}
    <GroupSelector {groups} {current} onSelect={(n) => selectGroup(n)} />

    {#if group?.sku_fields?.length}
      <p class="notice">{t("memoryFilterNote")}</p>
    {/if}

    {#if group?.stale}
      <p class="notice" role="status">{t("staleData")}</p>
    {/if}

    <div class="layout" class:show-filters={showFilters} style="margin-top:14px">
      {#if showFilters}
        <FacetSidebar
          facets={visibleFacets}
          currencies={group?.price_currencies || []}
          {currency}
          onCurrency={setCurrency}
          {search}
          {tagFilters}
          {rangeFilters}
          {hasActiveFilters}
          onSearch={setSearch}
          onToggleTag={toggleTag}
          onRange={setRange}
          onReset={resetFilters}
          onClose={closeFilters}
        />
      {/if}

      <section>
        <div class="results-head">
          {#if hasFacets}
            <button
              class="btn-filter"
              class:active={showFilters}
              onclick={toggleFilters}
            >
              <span class="ic">☰</span> {t("filter")}{activeFilterCount ? ` · ${activeFilterCount}` : ""}
            </button>
          {/if}
          <span class="count">{filtered.length} / {group?.total ?? 0}{t("itemsSuffix")}</span>
          <div class="spacer"></div>
          {#if sortOptions.length}
            <label class="sort">
              {t("sort")}:
              <select bind:value={sortKey} onchange={syncUrl}>
                <option value="">{t("byName")}</option>
                {#each sortOptions as o}
                  <option value={o.key}>{o.label} ↓</option>
                {/each}
              </select>
            </label>
          {/if}
        </div>

        {#if loadingGroup}
          <div class="spinner"></div>
        {:else if error}
          <p class="notice error">{error}</p>
        {:else if filtered.length === 0}
          <p class="notice">{t("noResults")}</p>
        {:else}
          <div class="grid" class:memory-grid={!!group?.sku_fields?.length}>
            {#each filtered as item (item.title)}
              <ProductCard
                {item}
                card={group?.card}
                {ranges}
                selected={compareSet.some((c) => c.title === item.title)}
                disabled={compareSet.length >= COMPARE_MAX &&
                  !compareSet.some((c) => c.title === item.title)}
                onToggleCompare={toggleCompare}
              />
            {/each}
          </div>
        {/if}
      </section>
    </div>

    {#if showFilters}
      <div
        class="backdrop"
        onclick={closeFilters}
        onkeydown={(e) => e.key === "Escape" && closeFilters()}
        role="button"
        tabindex="-1"
        aria-label={t("closeFilters")}
      ></div>
    {/if}

    {#if compareSet.length > 0 && !showCompare}
      <CompareBar
        items={compareSet}
        max={COMPARE_MAX}
        onRemove={removeCompare}
        onClear={clearCompare}
        onCompare={openCompare}
      />
    {/if}

    {#if showCompare}
      <CompareView
        items={compareSet}
        fields={group?.spec_fields || []}
        card={group?.card}
        max={COMPARE_MAX}
        onRemove={removeCompare}
        onClose={closeCompare}
      />
    {/if}
  {/if}
</div>
