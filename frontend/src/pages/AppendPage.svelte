<script>
  // 기존 위키 문서 수정 — 대상 문서 자동완성, 추가 내용, 지시사항, 이미지
  import ImageFields from "../components/ImageFields.svelte";
  import { api } from "../lib/api.js";
  import { catalog } from "../lib/catalog.svelte.js";
  import { debounce } from "../lib/debounce.js";
  import { discardUsedDraft } from "../lib/drafts.svelte.js";
  import {
    APPEND_BACKUP_FIELDS,
    DRAFT_APPEND,
    appendForm as form,
    buildFormData,
    resetAppendForm,
    textSnapshot
  } from "../lib/forms.svelte.js";
  import { saveLocalDraft } from "../lib/localDrafts.js";
  import { runTask, task } from "../lib/task.svelte.js";

  const FAILURE_MESSAGE = "문서 수정에 실패했습니다. 임시저장 버튼을 눌러 입력 내용을 보관하세요.";
  const SUGGESTION_DEBOUNCE_MS = 250;

  let formError = $state("");
  let suggestions = $state([]);
  let suggestionsOpen = $state(false);
  let activeIndex = $state(-1);
  let suggestionController = null;

  const overLimit = $derived(form.text.length > catalog.maxAppendText);

  $effect(() => {
    const snapshot = textSnapshot(form, APPEND_BACKUP_FIELDS);
    const timer = setTimeout(() => saveLocalDraft(DRAFT_APPEND, snapshot), 400);
    return () => clearTimeout(timer);
  });

  async function fetchSuggestions() {
    const prefix = form.pageTitle.trim();
    suggestionController?.abort();
    if (!prefix) {
      suggestions = [];
      suggestionsOpen = false;
      return;
    }
    suggestionController = new AbortController();
    try {
      suggestions = await api.get("/pages", {
        query: { prefix, limit: 10 },
        signal: suggestionController.signal
      });
      activeIndex = -1;
      suggestionsOpen = suggestions.length > 0;
    } catch (error) {
      if (error?.name !== "AbortError") suggestionsOpen = false;
    }
  }

  const scheduleSuggestions = debounce(fetchSuggestions, SUGGESTION_DEBOUNCE_MS);
  $effect(() => () => {
    scheduleSuggestions.cancel();
    suggestionController?.abort();
  });

  function pick(title) {
    form.pageTitle = title;
    suggestionsOpen = false;
  }

  function onTitleKeydown(event) {
    if (!suggestionsOpen) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      activeIndex = (activeIndex + step + suggestions.length) % suggestions.length;
    } else if (event.key === "Enter" && activeIndex >= 0) {
      event.preventDefault();
      pick(suggestions[activeIndex]);
    } else if (event.key === "Escape") {
      suggestionsOpen = false;
    }
  }

  function validate() {
    if (!form.pageTitle.trim()) return "대상 위키 문서를 입력하세요.";
    const hasInput =
      form.text.trim() || form.images.length || form.representative.length || form.instruction.trim();
    if (!hasInput) return "추가할 내용, 이미지, 지시사항 중 하나 이상이 필요합니다.";
    if (overLimit) return `텍스트는 최대 ${catalog.maxAppendText.toLocaleString()}자까지 입력할 수 있습니다.`;
    if (form.images.length > catalog.maxImages) return `이미지는 최대 ${catalog.maxImages}장까지 업로드할 수 있습니다.`;
    return "";
  }

  async function submit(event) {
    event.preventDefault();
    formError = validate();
    if (formError) return;

    const body = buildFormData(
      { page_title: form.pageTitle.trim(), text: form.text, instruction: form.instruction },
      form
    );
    await runTask(() => api.post("/append", { form: body }), {
      busyMessage: "데이터를 전송하고 있습니다...",
      failureMessage: FAILURE_MESSAGE,
      onSuccess: () => {
        discardUsedDraft(DRAFT_APPEND);
        resetAppendForm();
      }
    });
  }
</script>

<form class="tool-panel form-grid" onsubmit={submit} novalidate>
  {#if formError}
    <div class="notice error" role="alert">{formError}</div>
  {/if}

  <label class="full autocomplete">
    <span>대상 위키 문서 *</span>
    <input
      bind:value={form.pageTitle}
      oninput={scheduleSuggestions}
      onfocus={fetchSuggestions}
      onkeydown={onTitleKeydown}
      onblur={() => setTimeout(() => (suggestionsOpen = false), 150)}
      type="text"
      required
      autocomplete="off"
      role="combobox"
      aria-expanded={suggestionsOpen}
      aria-controls="page-suggestions"
      aria-autocomplete="list"
      placeholder="문서 제목을 입력하면 자동완성됩니다"
    />
    {#if suggestionsOpen}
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

  <label class="full">
    <span>추가·반영할 내용 <small class="optional-label">(선택)</small></span>
    <textarea
      bind:value={form.text}
      rows="7"
      placeholder="문서에 반영할 새 정보를 적어주세요. 비워 두고 지시사항만으로 기존 문서를 고칠 수도 있습니다."
    ></textarea>
    <small class:over={overLimit}>
      {form.text.length.toLocaleString()} / {catalog.maxAppendText.toLocaleString()}자
    </small>
  </label>

  <label class="full">
    <span>지시사항 <small class="optional-label">(선택)</small></span>
    <textarea
      bind:value={form.instruction}
      rows="4"
      placeholder="예: 성능 비교 섹션을 새로 써줘 / 오래된 스펙 문단을 최신 정보로 바꿔줘 / 빈 정보칸을 본문 내용으로 채워줘"
    ></textarea>
  </label>

  <ImageFields
    aiLabel="추가할 이미지"
    max={catalog.maxImages}
    bind:images={form.images}
    bind:representative={form.representative}
  />

  <p class="full append-note">
    AI가 기존 문서 전체(본문·인포박스·섹션)를 지시에 맞게 수정합니다. 추가 내용·이미지·지시사항 중 하나만
    있어도 됩니다. 업로드한 대표 사진은 인포박스 사진 필드에 반영되고, 추가 이미지는 갤러리 섹션으로 붙습니다.
  </p>

  <button class="primary-action" type="submit" disabled={task.busy}>
    {task.busy ? "처리 중..." : "문서 수정 시작"}
  </button>
</form>
