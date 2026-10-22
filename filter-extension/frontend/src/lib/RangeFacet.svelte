<script>
  import { fmtNum } from "../format.js";

  let { facet, value = {}, onChange } = $props();

  function update(key, raw) {
    const num = raw === "" ? null : Number(raw);
    onChange(facet.field, { ...value, [key]: Number.isNaN(num) ? null : num });
  }
</script>

<div class="facet">
  <div class="facet-label">
    <span>{facet.label}</span>
    {#if facet.unit}<span class="unit">{facet.unit}</span>{/if}
  </div>
  <div class="range-row">
    <input
      type="number"
      placeholder={fmtNum(facet.min)}
      value={value.min ?? ""}
      oninput={(e) => update("min", e.currentTarget.value)}
    />
    <span class="sep">–</span>
    <input
      type="number"
      placeholder={fmtNum(facet.max)}
      value={value.max ?? ""}
      oninput={(e) => update("max", e.currentTarget.value)}
    />
  </div>
  <div class="range-hint">{fmtNum(facet.min)} ~ {fmtNum(facet.max)}</div>
</div>
