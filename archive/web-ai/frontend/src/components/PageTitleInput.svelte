<script>
  // 기존 위키 문서 제목 입력 — 입력하는 동안 /pages 검색 결과를 자동완성 목록으로 보여 준다
  import { api } from "../lib/api.js";
  import { debounce } from "../lib/debounce.js";

  let { value = $bindable("") } = $props();

  const SUGGESTION_DEBOUNCE_MS = 250;
  const SUGGESTION_LIMIT = 10;

  let suggestions = $state([]);
  let open = $state(false);
  let activeIndex = $state(-1);
  let controller = null;

  async function fetchSuggestions() {
    const prefix = value.trim();
    controller?.abort();
    if (!prefix) {
      suggestions = [];
      open = false;
      return;
    }
    controller = new AbortController();
    try {
      suggestions = await api.get("/pages", {
        query: { prefix, limit: SUGGESTION_LIMIT },
        signal: controller.signal
      });
      activeIndex = -1;
      open = suggestions.length > 0;
    } catch (error) {
      if (error?.name !== "AbortError") open = false;
    }
  }

  const scheduleSuggestions = debounce(fetchSuggestions, SUGGESTION_DEBOUNCE_MS);
  $effect(() => () => {
    scheduleSuggestions.cancel();
    controller?.abort();
  });

  function pick(title) {
    value = title;
    open = false;
  }

  function onKeydown(event) {
    if (!open) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      activeIndex = (activeIndex + step + suggestions.length) % suggestions.length;
    } else if (event.key === "Enter" && activeIndex >= 0) {
      event.preventDefault();
      pick(suggestions[activeIndex]);
    } else if (event.key === "Escape") {
      open = false;
    }
  }
</script>

<label class="full autocomplete">
  <span>대상 위키 문서 *</span>
  <input
    bind:value
    oninput={scheduleSuggestions}
    onfocus={fetchSuggestions}
    onkeydown={onKeydown}
    onblur={() => setTimeout(() => (open = false), 150)}
    type="text"
    required
    autocomplete="off"
    role="combobox"
    aria-expanded={open}
    aria-controls="page-suggestions"
    aria-autocomplete="list"
    placeholder="문서 제목을 입력하면 자동완성됩니다"
  />
  {#if open}
    <ul class="suggestions" id="page-suggestions" role="listbox">
      {#each suggestions as suggestion, index (suggestion)}
        <li role="option" aria-selected={index === activeIndex}>
          <button
            type="button"
            class:active={index === activeIndex}
            onmousedown={(event) => event.preventDefault()}
            onclick={() => pick(suggestion)}>{suggestion}</button
          >
        </li>
      {/each}
    </ul>
  {/if}
  <small>기존에 존재하는 위키 문서를 선택하세요. (본문·틀·분류 등 모든 네임스페이스)</small>
</label>
