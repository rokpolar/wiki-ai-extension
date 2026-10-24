<script>
  import SpecBar from "./SpecBar.svelte";
  import { fmtWithUnit } from "../format.js";
  import { t } from "../i18n.svelte.js";

  let { item, card, ranges, selected = false, disabled = false, onToggleCompare } = $props();

  const badges = $derived(
    (card?.card_tags || [])
      .flatMap((f) => item.tags?.[f] || [])
      .slice(0, 4)
  );

  const metricLabel = $derived(card?.card_metric);
  const metricValue = $derived(metricLabel ? item.num?.[metricLabel] : null);
  const metricUnit = $derived(metricLabel ? ranges?.[metricLabel]?.unit : null);

  const specBars = $derived(
    (card?.spec_bars || [])
      .map((sb) => ({
        ...sb,
        value: item.num?.[sb.field],
        min: ranges?.[sb.field]?.min ?? 0,
        max: ranges?.[sb.field]?.max ?? 0
      }))
      .filter((sb) => sb.value != null)
  );
</script>

<div class="card" class:selected>
  {#if onToggleCompare}
    <button
      type="button"
      class="compare-toggle"
      class:on={selected}
      disabled={disabled && !selected}
      aria-pressed={selected}
      title={selected ? t("compareRemoveTitle") : t("compareAddTitle")}
      onclick={() => onToggleCompare(item)}
    >
      {selected ? t("compareAdded") : t("compareAdd")}
    </button>
  {/if}
  <a class="thumb {item.image_url ? '' : 'empty'}" href={item.url} target="_blank" rel="noopener">
    {#if item.image_url}
      <img src={item.image_url} alt={item.title} loading="lazy" />
    {:else}
      {t("noImage")}
    {/if}
  </a>
  <div class="card-main">
    <a class="title" href={item.url} target="_blank" rel="noopener">{item.title}</a>
    {#if badges.length}
      <div class="badges">
        {#each badges as b}<span class="badge">{b}</span>{/each}
      </div>
    {/if}
  </div>
  <div class="card-specs">
    {#each card?.card_fields || [] as field}
      {#if item.display?.[field]}<p class="card-spec-row"><strong>{field}</strong> {item.display[field]}</p>{/if}
    {/each}
    {#each card?.spec_bars || [] as bar}
      {#if item.num?.[bar.field] == null && item.display?.[bar.field]}
        <p class="card-spec-row"><strong>{bar.label || bar.field}</strong> {item.display[bar.field]}</p>
      {/if}
    {/each}
    {#if item.skus?.length}
      <details class="sku-details"><summary>{t("skuCount", { count: item.skus.length })}</summary>
        <ul>{#each item.skus as sku}<li><strong>{sku.sku}</strong><br />
          {#if sku.tags?.["용량"]?.length}{sku.tags["용량"].join(" / ")} GB · {/if}
          {#if sku.tags?.["동작 클럭"]?.length}{sku.tags["동작 클럭"].join(" / ")} MT/s · {/if}
          {sku.tags?.["램 타이밍"]?.join(" / ") || ""}
          {#if sku.tags?.["동작 전압"]?.length} · {sku.tags["동작 전압"].join(" / ")} V{/if}
        </li>{/each}</ul>
      </details>
    {/if}
    {#if metricValue != null}
      <div class="metric"><strong>{fmtWithUnit(metricValue, metricUnit)}</strong> · {metricLabel}</div>
    {/if}
    {#each specBars as sb}
      <SpecBar label={sb.label || sb.field} value={sb.value} unit={sb.unit} min={sb.min} max={sb.max} />
    {/each}
  </div>
</div>

<style>
  .card-spec-row { margin: .35rem 0; overflow-wrap: anywhere; }
  .sku-details { margin-top: .6rem; overflow-wrap: anywhere; }
  .sku-details summary { cursor: pointer; }
  .sku-details ul { padding-left: 1.2rem; }
  .sku-details li { margin: .6rem 0; }
</style>
