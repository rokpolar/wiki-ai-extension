<script>
  import { t } from "../i18n.svelte.js";

  let { groups = [], current = "", onSelect } = $props();
</script>

<div class="group-select">
  <label for="group-select-input">{t("group")}</label>
  <select
    id="group-select-input"
    value={current}
    onchange={(e) => onSelect(e.currentTarget.value)}
  >
    {#each groups as g (g.name)}
      <option value={g.name}>{g.label}{g.count ? ` · ${g.count}` : ""}</option>
    {/each}
  </select>
</div>
