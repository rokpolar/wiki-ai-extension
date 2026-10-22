<script>
  import { t } from "../i18n.svelte.js";

  let { value = "", onInput } = $props();
</script>

<div class="search-box">
  <input
    type="search"
    placeholder={t("searchPlaceholder")}
    {value}
    oninput={(e) => onInput(e.currentTarget.value)}
  />
</div>
