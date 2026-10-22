<script>
  import { fmtWithUnit } from "../format.js";

  let { label, value, unit, min = 0, max = 0 } = $props();

  const pct = $derived(
    max > min && value != null ? Math.max(4, Math.min(100, ((value - min) / (max - min)) * 100)) : 0
  );
</script>

{#if value != null}
  <div class="specbar">
    <div class="specbar-top">
      <span>{label}</span>
      <span>{fmtWithUnit(value, unit)}</span>
    </div>
    <div class="track"><div class="fill" style="width: {pct}%"></div></div>
  </div>
{/if}
