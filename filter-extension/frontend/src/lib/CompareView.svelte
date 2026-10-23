<script>
  import { t } from "../i18n.svelte.js";

  let { items = [], fields = [], card, max = 4, onRemove, onClose } = $props();

  // 선택된 제품 중 하나라도 값이 있는 필드만 비교 행으로 노출
  const rows = $derived(
    fields.filter((f) => items.some((it) => it.spec?.[f.field] != null && it.spec[f.field] !== ""))
  );
</script>

<div class="compare-view">
  <header class="compare-head">
    <h2>{t("compareTitle")} <span class="compare-sub">{items.length}{t("itemsSuffix")}</span></h2>
    <button type="button" class="btn-ghost" onclick={onClose}>{t("backToList")}</button>
  </header>

  <div class="compare-table-wrap">
    <table class="compare-table" style={`--compare-columns: ${items.length + (items.length < max ? 1 : 0)}`}>
      <colgroup><col class="label-width" />{#each items as item (item.title)}<col class="spec-width" />{/each}{#if items.length < max}<col class="spec-width" />{/if}</colgroup>
      <thead>
        <tr>
          <th class="row-label corner">{t("model")}</th>
          {#each items as item (item.title)}
            <th class="product-col">
              <button
                type="button"
                class="col-remove"
                title={t("remove")}
                aria-label={t("removeAria", { name: item.title })}
                onclick={() => onRemove(item.title)}
              >✕</button>
              <a class="col-thumb {item.image_url ? '' : 'empty'}" href={item.url} target="_blank" rel="noopener">
                {#if item.image_url}
                  <img src={item.image_url} alt={item.title} loading="lazy" />
                {:else}
                  {t("noImage")}
                {/if}
              </a>
              <a class="col-name" href={item.url} target="_blank" rel="noopener">{item.title}</a>
            </th>
          {/each}
          {#if items.length < max}
            <th class="product-col add-col">
              <span class="add-hint">{t("addMoreHint")}</span>
            </th>
          {/if}
        </tr>
      </thead>
      <tbody>
        {#each rows as row (row.field)}
          <tr>
            <th class="row-label" scope="row">{row.label}</th>
            {#each items as item (item.title)}
              <td><div>{item.spec?.[row.field] ?? t("unknown")}</div>
                {#if item.details?.[row.field] && item.details[row.field] !== item.spec?.[row.field]}
                  <details class="source-detail"><summary>{t("sourceDetails")}</summary><p>{item.details[row.field]}</p></details>
                {/if}
              </td>
            {/each}
            {#if items.length < max}<td class="add-col"></td>{/if}
          </tr>
        {/each}
        {#if rows.length === 0}
          <tr>
            <td class="empty-row" colspan={items.length + (items.length < max ? 2 : 1)}>
              {t("noSpec")}
            </td>
          </tr>
        {/if}
      </tbody>
    </table>
  </div>
</div>
