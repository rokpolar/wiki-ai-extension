<script>
  let { facet, selected = [], onToggle } = $props();
</script>

<div class="facet">
  <div class="facet-label">
    <span>{facet.label}</span>
    {#if facet.unit}<span class="unit">{facet.unit}</span>{/if}
  </div>
  <div class="tag-list">
    {#each facet.options as opt}
      <button
        type="button"
        aria-pressed={selected.includes(opt.value)}
        class="tag-btn {selected.includes(opt.value) ? 'on' : ''}"
        onclick={() => onToggle(facet.field, opt.value)}
      >
        {opt.value}<span class="count">{opt.count}</span>
      </button>
    {/each}
  </div>
</div>
