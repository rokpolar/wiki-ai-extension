<script>
  import SearchBox from "./SearchBox.svelte";
  import TagFacet from "./TagFacet.svelte";
  import RangeFacet from "./RangeFacet.svelte";
  import { t } from "../i18n.svelte.js";

  let {
    facets = [],
    currencies = [],
    currency = "",
    onCurrency,
    search = "",
    tagFilters = {},
    rangeFilters = {},
    onSearch,
    onToggleTag,
    onRange,
    onReset,
    onClose,
    hasActiveFilters = false
  } = $props();
</script>

<aside class="sidebar">
  <div class="sidebar-head">
    <h2>{t("filter")}</h2>
    <div class="sidebar-head-actions">
      {#if hasActiveFilters}
        <button onclick={onReset}>{t("reset")}</button>
      {/if}
      <button class="sidebar-close" onclick={onClose} aria-label={t("closeFilters")}>✕</button>
    </div>
  </div>

  <SearchBox value={search} onInput={onSearch} />

  {#if currencies.length}
    <label class="facet">
      <span>{t("priceCurrency")}</span>
      <select value={currency} onchange={(event) => onCurrency(event.currentTarget.value)}>
        {#each currencies as code}<option value={code}>{code}</option>{/each}
      </select>
    </label>
  {/if}

  <div class="facets">
    {#each facets as facet (facet.field)}
      {#if facet.widget === "tags"}
        <TagFacet {facet} selected={tagFilters[facet.field] || []} onToggle={onToggleTag} />
      {:else if facet.widget === "range" || facet.widget === "dimensions"}
        <RangeFacet {facet} value={rangeFilters[facet.field] || {}} onChange={onRange} />
      {/if}
    {/each}
  </div>

  {#if facets.length === 0}
    <p class="notice">{t("noFacets")}</p>
  {/if}
</aside>
