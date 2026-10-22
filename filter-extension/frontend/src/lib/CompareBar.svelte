<script>
  import { t } from "../i18n.svelte.js";

  let { items = [], max = 4, onRemove, onClear, onCompare } = $props();
</script>

<div class="compare-bar" role="region" aria-label={t("compareBarLabel")}>
  <div class="compare-bar-list">
    {#each items as item (item.title)}
      <div class="compare-chip">
        <span class="chip-thumb {item.image_url ? '' : 'empty'}">
          {#if item.image_url}
            <img src={item.image_url} alt={item.title} loading="lazy" />
          {/if}
        </span>
        <span class="chip-name">{item.title}</span>
        <button
          type="button"
          class="chip-remove"
          title={t("remove")}
          aria-label={t("removeAria", { name: item.title })}
          onclick={() => onRemove(item.title)}
        >✕</button>
      </div>
    {/each}
    {#each Array(Math.max(0, max - items.length)) as _, i (i)}
      <div class="compare-chip empty-slot">{t("addProduct")}</div>
    {/each}
  </div>

  <div class="compare-bar-actions">
    <span class="compare-count">{items.length} / {max}</span>
    <button type="button" class="btn-ghost" onclick={onClear}>{t("clearAll")}</button>
    <button
      type="button"
      class="btn-primary"
      disabled={items.length < 2}
      onclick={onCompare}
    >{t("doCompare")}</button>
  </div>
</div>
